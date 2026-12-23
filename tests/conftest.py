import os

# Set before any project module is imported. load_dotenv() does not override
# existing variables, so a developer's real credentials are never used here.
os.environ.update({
    "DISCORD_TOKEN": "test-token",
    "MONGO_URI": "mongodb://127.0.0.1:1",
    "PAYOS_CLIENT_ID": "test-client",
    "PAYOS_API_KEY": "test-api-key",
    "PAYOS_CHECKSUM_KEY": "test-checksum-key",
})
