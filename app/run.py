import argparse
import os

import uvicorn

from .security import check_bind, check_startup


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--host", default=os.getenv("CNKI_DESK_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        check_bind(args.host)
        check_startup()
    except RuntimeError as error:
        parser.error(str(error))
    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        access_log=False,
        proxy_headers=False,
        workers=1,
    )


if __name__ == "__main__":
    main()
