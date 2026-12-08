from .nvidia import NvidiaProvider

_PROVIDERS = {
    "nvidia": NvidiaProvider(),
}


def get_provider(name: str):
    return _PROVIDERS.get(name)
