# CPA Gemini

This bundled provider registers only `cpa-gemini` and its custom alias. It uses the configured CPA endpoint for native generation and the paginated model catalog. Google account sign-in and Google's public providers stay with the separate official plugin.

The MIT licensed wire modules `native_adapter.py`, `schema.py`, and `long_decode.py` are unmodified copies of [NousResearch/hermes-official-plugins/google at 035163eb](https://github.com/NousResearch/hermes-official-plugins/tree/035163ebd1e1163f5ae3bb9a4510781372ace7ca/google), matching `plugin-catalog/google.yaml` at Hermes v1.0.8. The upstream license is included. Review the catalog pin at each upgrade and run the cloud image smoke tests against the replacement modules.
