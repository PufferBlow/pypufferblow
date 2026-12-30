"""Bot: the parts the lifecycle tests leave out (matching rules, argument conversion, groups, waiters, loops, run helpers)."""

from __future__ import annotations

import asyncio
import threading

import pytest

from pypufferblow.bot import Bot, BotContext, BotOptions, CommandOnCooldown, LoopTask
from pypufferblow.models.message_model import WebSocketMessage
from tests.bot.test_bot_sdk import FakeClient, build_message, create_bot


def sent(client: FakeClient) -> list[str]:
    return [m["message"] for m in client._channels.sent_messages]


def ready_bot(**kwargs):
    bot, client = create_bot(**kwargs)
    bot.authenticate()
    return bot, client


# ── command matching ──────────────────────────────────────────────


def test_a_command_named_after_its_function_and_matched_case_insensitively():
    bot, client = ready_bot()

    @bot.command()
    def Ping(ctx):
        ctx.reply("pong")

    bot.process_websocket_message(build_message("!PING"))
    assert sent(client) == ["pong"]


def test_case_sensitive_commands_need_the_exact_case():
    bot, client = ready_bot()

    @bot.command("Echo", case_sensitive=True, aliases=("E",))
    def echo(ctx, *words: str):
        ctx.reply(" ".join(words))

    bot.process_websocket_message(build_message("!echo no"))
    bot.process_websocket_message(build_message("!Echo yes"))
    bot.process_websocket_message(build_message("!e no"))
    bot.process_websocket_message(build_message("!E aliased"))

    assert sent(client) == ["yes", "aliased"]
    assert bot.get_command("Echo") and bot.get_command("echo") is None and bot.get_command("E")


def test_get_command_is_case_insensitive_by_default_and_help_can_show_hidden():
    bot, _ = ready_bot()

    @bot.command("status", aliases=("st",), description="Show status", usage="[verbose]")
    def status(ctx):
        pass

    @bot.command("secret", hidden=True)
    def secret(ctx):
        pass

    assert bot.get_command("STATUS") and bot.get_command("St") and bot.get_command("nope") is None
    assert [c.name for c in bot.get_commands()] == ["status"]
    assert [c.name for c in bot.get_commands(include_hidden=True)] == ["secret", "status"]
    text = bot.format_help("status")
    assert "Description: Show status" in text and "Usage: !status [verbose]" in text and "Aliases: !st" in text
    assert "!secret" in bot.format_help(include_hidden=True) and "!secret" not in bot.format_help()
    assert "!secret" in bot.format_help("secret", include_hidden=True)
    with pytest.raises(ValueError, match="Unknown command"):
        bot.format_help("secret")


def test_help_command_cannot_shadow_an_existing_command_and_reports_unknown_targets():
    bot, client = ready_bot()

    @bot.command("help")
    def mine(ctx):
        pass

    with pytest.raises(ValueError, match="already registered"):
        bot.install_help_command()

    other, other_client = ready_bot()
    other.install_help_command(name="commands", aliases=("h",))
    other.process_websocket_message(build_message("!h nonsense"))
    assert sent(other_client) == ["Unknown command: nonsense"]


def test_a_custom_prefix_and_a_bare_prefix():
    bot, client = ready_bot()

    @bot.command("hi", prefix="?")
    def hi(ctx):
        ctx.reply("hello")

    bot.process_websocket_message(build_message("!hi"))  # the default prefix does not trigger it
    bot.process_websocket_message(build_message("?"))  # nothing after the prefix
    bot.process_websocket_message(build_message("   "))
    bot.process_websocket_message(build_message("?hi"))

    assert sent(client) == ["hello"]


def test_unbalanced_quotes_are_a_command_error():
    bot, _ = ready_bot()
    errors: list[str] = []
    bot.error()(lambda ctx: errors.append(str(ctx.error)))

    @bot.command("say")
    def say(ctx, text: str):
        pass

    bot.process_websocket_message(build_message('!say "unterminated'))

    assert errors and "quotation" in errors[0].lower()


# ── arguments ─────────────────────────────────────────────────────


def test_arguments_are_converted_by_annotation():
    bot, client = ready_bot()
    seen: list[tuple] = []

    @bot.command("typed")
    def typed(ctx, count: int, ratio: float, on: bool, *rest: int):
        seen.append((count, ratio, on, rest))

    bot.process_websocket_message(build_message("!typed 3 0.5 off 1 2"))

    assert seen == [(3, 0.5, False, (1, 2))]


def test_argument_errors_are_reported_not_swallowed():
    bot, _ = ready_bot()
    errors: list[str] = []
    bot.error()(lambda ctx: errors.append(str(ctx.error)))

    @bot.command("one")
    def one(ctx, n: int):
        pass

    @bot.command("none")
    def none():
        pass

    @bot.command("flag")
    def flag(ctx, on: bool):
        pass

    bot.process_websocket_message(build_message("!one x"))
    bot.process_websocket_message(build_message("!one 1 2"))
    bot.process_websocket_message(build_message("!none extra"))
    bot.process_websocket_message(build_message("!flag maybe"))

    assert "invalid literal" in errors[0]
    assert errors[1] == "Too many command arguments provided"
    assert errors[2] == "Command handler does not accept arguments"
    assert "Cannot parse boolean" in errors[3]


@pytest.mark.parametrize("raw,expected", [("1", True), ("true", True), ("YES", True), ("on", True), ("0", False), ("false", False), ("No", False), ("off", False)])
def test_boolean_words(raw, expected):
    assert Bot._convert_argument(raw, bool) is expected


def test_union_and_untyped_arguments():
    assert Bot._convert_argument("7", int | None) == 7
    assert Bot._convert_argument("x", int | str) == "x"
    assert Bot._convert_argument("raw", object) == "raw"
    with pytest.raises(ValueError):
        Bot._convert_argument("x", int | None)


# ── message listeners ─────────────────────────────────────────────


def test_message_listener_filters():
    bot, _ = ready_bot()
    hits: list[str] = []

    @bot.on_message(startswith="deploy", contains="prod", channel_id="general")
    def deploy(ctx):
        hits.append(ctx.content)

    for text in ("deploy to prod", "deploy to staging", "now deploy prod", "deploy prod now"):
        bot.process_websocket_message(build_message(text))
    other = build_message("deploy prod")
    other.channel_id = "random"
    bot.process_websocket_message(other)

    assert hits == ["deploy to prod", "deploy prod now"]


def test_a_context_without_a_channel_cannot_reply():
    bot, _ = ready_bot()
    ctx = BotContext(bot=bot, event_name="startup")

    with pytest.raises(RuntimeError, match="channel_id"):
        ctx.reply("x")
    with pytest.raises(RuntimeError, match="mark message"):
        ctx.mark_as_read()
    assert ctx.content == "" and ctx.author_id is None and ctx.author_name is None
    with pytest.raises(RuntimeError):
        asyncio.run(ctx.reply_async("x"))
    with pytest.raises(RuntimeError):
        asyncio.run(ctx.mark_read_async())


def test_context_helpers_send_and_expose_the_apis():
    bot, client = ready_bot()
    message = build_message("  !x  ")
    ctx = BotContext(bot=bot, event_name="message", message=message)

    ctx.send("other", "direct", attachments=["a.png"])
    asyncio.run(ctx.reply_async("replied"))
    asyncio.run(ctx.send_async("other", "async direct"))
    asyncio.run(ctx.mark_read_async())
    ctx.mark_read()

    assert client._channels.sent_messages[0] == {"channel_id": "other", "message": "direct", "attachments": ["a.png"]}
    assert sent(client)[1:] == ["replied", "async direct"]
    assert len(client._channels.read_receipts) == 2
    assert ctx.command_text == "!x" and ctx.author_id == "user-1" and ctx.users is client.users and ctx.channels is client._channels


# ── groups ────────────────────────────────────────────────────────


def test_nested_groups_inherit_names_aliases_and_prefix():
    bot, client = ready_bot()
    admin = bot.group("admin", aliases=("adm",), prefix="!", description="Admin tools")
    users = admin.group("users", aliases=("u",))

    @users.command("ban", aliases=("b",))
    def ban(ctx, name: str):
        ctx.reply(f"banned {name}")

    @admin.command()
    def root(ctx):
        ctx.reply("admin root")

    for text in ("!admin users ban ada", "!adm u b bob", "!admin users b cy", "!admin"):
        bot.process_websocket_message(build_message(text))

    assert sent(client) == ["banned ada", "banned bob", "banned cy", "admin root"]
    assert users.name == "admin users" and users.description == "Admin tools"


# ── cooldowns and checks ──────────────────────────────────────────


def test_cooldown_validation_and_buckets():
    bot, client = ready_bot()
    with pytest.raises(ValueError):
        bot.cooldown(rate=0, per=1)
    with pytest.raises(ValueError):
        bot.cooldown(rate=1, per=0)
    with pytest.raises(ValueError, match="bucket"):
        bot.cooldown(rate=1, per=1, bucket="server")

    @bot.command("once")
    @bot.cooldown(rate=1, per=60, bucket="channel")
    def once(ctx):
        ctx.reply("ok")

    errors: list[Exception] = []
    bot.error()(lambda ctx: errors.append(ctx.error))
    first = build_message("!once")
    second = build_message("!once", username="bob")  # same channel, other user: still limited
    elsewhere = build_message("!once")
    elsewhere.channel_id = "random"
    for message in (first, second, elsewhere):
        bot.process_websocket_message(message)

    assert sent(client) == ["ok", "ok"]
    assert len(errors) == 1 and isinstance(errors[0], CommandOnCooldown) and errors[0].retry_after > 0


def test_resetting_cooldowns_by_name_by_bucket_and_for_unknown_commands():
    bot, client = ready_bot()

    @bot.command("slow")
    @bot.cooldown(rate=1, per=60, bucket="user")
    def slow(ctx):
        ctx.reply("ok")

    errors: list[Exception] = []
    bot.error()(lambda ctx: errors.append(ctx.error))
    bot.process_websocket_message(build_message("!slow"))
    bot.process_websocket_message(build_message("!slow"))
    assert len(errors) == 1

    context = BotContext(bot=bot, event_name="command", message=build_message("!slow"))
    assert bot.reset_command_cooldown("slow", context=context) == 1
    bot.process_websocket_message(build_message("!slow"))
    assert bot.reset_command_cooldown(slow, bucket_key="user-1") == 1
    assert bot.reset_command_cooldown("slow") == 0
    with pytest.raises(ValueError, match="Unknown command"):
        bot.reset_command_cooldown("missing")


def test_global_checks_and_async_predicates():
    bot, client = ready_bot()
    bot.add_check(lambda ctx: ctx.author_name != "mallory")

    async def is_not_loud(ctx):
        return "!!" not in ctx.content

    @bot.command("hello")
    @bot.check(is_not_loud)
    def hello(ctx):
        ctx.reply("hi")

    errors: list[str] = []
    bot.error()(lambda ctx: errors.append(str(ctx.error)))
    bot.process_websocket_message(build_message("!hello"))
    bot.process_websocket_message(build_message("!hello", username="mallory"))
    bot.process_websocket_message(build_message("!hello now!!"))

    assert sent(client) == ["hi"]
    assert len(errors) == 2 and all("Command check failed" in e for e in errors)


def test_async_predicates_are_refused_inside_a_running_loop():
    async def predicate(ctx):
        return True

    async def run():
        with pytest.raises(RuntimeError, match="synchronous predicate"):
            Bot._evaluate_predicate(predicate, BotContext(bot=None, event_name="x"))

    asyncio.run(run())


# ── errors and handlers ───────────────────────────────────────────


def test_errors_inside_the_error_handler_are_raised():
    bot, _ = ready_bot()

    @bot.error()
    def broken(ctx):
        raise RuntimeError("handler failed")

    @bot.command("x")
    def x(ctx):
        raise ValueError("first")

    with pytest.raises(RuntimeError, match="handler failed"):
        bot.process_websocket_message(build_message("!x"))


def test_a_failing_before_hook_skips_the_command_but_still_runs_after_hooks():
    bot, client = ready_bot()
    after: list[bool] = []
    bot.error()(lambda ctx: None)

    @bot.before_command()
    def before(ctx):
        raise RuntimeError("no")

    @bot.after_command()
    def done(ctx):
        after.append(ctx.error is not None)

    @bot.command("run")
    def run(ctx):
        ctx.reply("ran")

    bot.process_websocket_message(build_message("!run"))

    assert sent(client) == [] and after == [True]


def test_async_handlers_run_to_completion_outside_and_inside_a_loop():
    bot, client = ready_bot()

    @bot.command("later")
    async def later(ctx):
        await asyncio.sleep(0)
        ctx.reply("done")

    bot.process_websocket_message(build_message("!later"))
    assert sent(client) == ["done"]

    async def inside():
        bot.process_websocket_message(build_message("!later"))
        await asyncio.sleep(0.05)

    asyncio.run(inside())
    assert sent(client) == ["done", "done"]


# ── lifecycle validation and the sync/async run helpers ───────────


def test_lifecycle_rejects_unknown_events():
    bot, _ = create_bot()
    with pytest.raises(ValueError, match="Unsupported lifecycle event"):
        bot.lifecycle("exploded")
    with pytest.raises(ValueError, match="Unsupported lifecycle event"):
        asyncio.run(bot.wait_for_lifecycle("exploded"))


def test_lifecycle_filter_and_check():
    bot, _ = create_bot()
    seen: list[str] = []

    @bot.lifecycle("connect", check=lambda ctx: True)
    def on_connect(ctx):
        seen.append(ctx.lifecycle_event)

    @bot.lifecycle()
    def any_event(ctx):
        seen.append("any:" + ctx.lifecycle_event)

    bot.start()
    bot.stop()

    assert "connect" in seen and "any:startup" in seen and "any:stopped" in seen


def test_wait_helpers_time_out_and_return_immediately_when_ready():
    bot, _ = create_bot()

    async def run():
        with pytest.raises(asyncio.TimeoutError):
            await bot.wait_until_ready(timeout=0.05)
        with pytest.raises(asyncio.TimeoutError):
            await bot.wait_for("message", timeout=0.05)
        bot._ready = True
        await bot.wait_until_ready()  # already ready: no waiting

    asyncio.run(run())


def test_wait_for_uses_a_check_and_reports_a_failing_check():
    bot, _ = ready_bot()

    async def run():
        waiter = asyncio.create_task(bot.wait_for("message", check=lambda ctx: ctx.content == "go", timeout=2))
        await asyncio.sleep(0.05)
        await asyncio.to_thread(bot.process_websocket_message, build_message("no"))
        await asyncio.to_thread(bot.process_websocket_message, build_message("go"))
        assert (await waiter).content == "go"

        def explode(ctx):
            raise KeyError("bad check")

        failing = asyncio.create_task(bot.wait_for("message", check=explode, timeout=2))
        await asyncio.sleep(0.05)
        await asyncio.to_thread(bot.process_websocket_message, build_message("x"))
        with pytest.raises(KeyError):
            await failing

    asyncio.run(run())


def test_run_loops_until_stopped_and_stops_on_interrupt():
    bot, client = create_bot()
    threading.Timer(0.2, bot.stop).start()
    bot.run(poll_interval=0.01)
    assert client._websocket.connected is False

    bot, client = create_bot()

    def interrupt(seconds):
        raise KeyboardInterrupt

    import pypufferblow.bot as module

    original = module.time.sleep
    module.time.sleep = interrupt
    try:
        with pytest.raises(KeyboardInterrupt):
            bot.run()
    finally:
        module.time.sleep = original
    assert bot._running is False


def test_run_async_and_context_managers():
    bot, client = create_bot()

    async def run():
        task = asyncio.create_task(bot.run_async(poll_interval=0.01))
        await asyncio.sleep(0.1)
        assert bot._running is True
        await bot.stop_async()
        await asyncio.wait_for(task, 2)

    asyncio.run(run())

    other, other_client = create_bot()
    with other:
        assert other_client._websocket.connected is True
    assert other_client._websocket.connected is False


def test_authenticate_reuses_a_session_and_can_sign_up():
    bot, client = create_bot()
    assert bot.authenticate(sign_up=True) == "fake-token" and client.users.sign_up_calls == 1
    assert bot.authenticate() == "fake-token" and client.users.sign_in_calls == 0


def test_a_client_without_apis_is_a_clear_error():
    class Bare:
        users = None
        channels = None
        websocket = None

    bot = Bot(BotOptions(host="localhost", port=7575, username="b", password="p"), client=Bare())
    with pytest.raises(RuntimeError, match="users API"):
        bot.authenticate()
    with pytest.raises(RuntimeError, match="channels API"):
        bot.send_message("c", "x")
    with pytest.raises(RuntimeError, match="channels API"):
        bot.mark_message_as_read("c", "m")


# ── loop tasks ────────────────────────────────────────────────────


def test_loop_task_validation_and_restart():
    bot, _ = create_bot()
    with pytest.raises(ValueError):
        LoopTask(bot, lambda ctx: None, seconds=0)
    with pytest.raises(ValueError):
        LoopTask(bot, lambda ctx: None, seconds=1, count=0)

    ran = threading.Event()

    @bot.loop(seconds=0.01, wait_until_ready=False, autostart=False)
    def tick(ctx):
        ran.set()

    assert tick.start() is tick and tick.start() is tick  # starting twice keeps one thread
    assert ran.wait(1) and tick.is_running
    tick.restart()
    assert tick.is_running
    tick.stop()
    tick.stop()  # stopping a stopped loop is harmless
    assert not tick.is_running and tick.current_loop >= 1


def test_loop_errors_without_a_loop_handler_go_to_the_bot_error_handler():
    bot, _ = create_bot()
    seen: list[str] = []
    done = threading.Event()
    bot.error()(lambda ctx: (seen.append(str(ctx.error)), done.set()))

    @bot.loop(seconds=0.01, count=1, wait_until_ready=False)
    def broken(ctx):
        raise RuntimeError("tick failed")

    broken.start()
    assert done.wait(1)
    broken.stop()
    assert seen == ["tick failed"]
