from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("hirocorebot")
except PackageNotFoundError:
    __version__ = "unknown"

NAME = "HiroCoreBot"
VERSION = __version__
