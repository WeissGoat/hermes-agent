"""Register the named CPA relay independently of the optional Google plugin."""

from providers import register_provider

from .relay import relay

register_provider(relay)
