"""Prepare configuration for the add-on services."""

import argparse
import logging
from pathlib import Path

from pydantic import ValidationError
from yaml import YAMLError

from dao.prog.config.loader import (
    ConfigurationLoader,
    ConfigValidationError,
    load_v3_configuration,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("options", type=Path, help="Path to the options file")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        loader = ConfigurationLoader(args.options)
        loader.load_and_validate()
        load_v3_configuration(loader.config_path)
    except ValidationError as exc:
        logging.error("Could not prepare configuration: %s", ConfigValidationError(exc))
    except YAMLError:
        logging.error("Could not prepare configuration: invalid YAML in options or secrets")
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        logging.error("Could not prepare configuration: %s", exc)
    else:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
