def main() -> None:
    import uvicorn

    uvicorn.run("backend.main:create_app", factory=True, access_log=False)
