import httpx

client = httpx.Client(timeout=90)
pages = [
    "/login",
    "/",
    "/terminal",
    "/scanner",
    "/strategies",
    "/backtest",
    "/paper",
    "/portfolio",
    "/history",
    "/risk",
    "/news",
    "/analyst",
    "/models",
    "/exchanges",
    "/notifications",
    "/settings",
]
for path in pages:
    response = client.get("http://127.0.0.1:3010" + path)
    print(path, response.status_code, "EXBOT" in response.text, len(response.text))
