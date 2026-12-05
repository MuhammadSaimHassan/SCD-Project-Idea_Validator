"""Keep KB unit tests isolated from service endpoints in a developer .env."""

import os

os.environ["VECTOR_STORE_URL"] = ""
