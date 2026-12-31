"""A real Pufferblow server for the live tests. Run with the server's Python: ``server.py DATABASE_URI PORT``."""

import sys

import uvicorn
from pufferblow.api.api import api
from pufferblow.core.bootstrap import api_initializer

database_uri, port = sys.argv[1], int(sys.argv[2])
api_initializer.load_objects(database_uri=database_uri)
api_initializer.server_manager.create_server(server_name="Live tests", server_welcome_message="hi")
api_initializer.user_manager.sign_up(username="owner", password="owner-password-1", is_owner=True)
uvicorn.run(api, host="127.0.0.1", port=port, lifespan="off", log_level="warning")
