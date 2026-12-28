"""Start Open Researcher with Python's standard library."""

from researcher.server import serve


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    serve()
