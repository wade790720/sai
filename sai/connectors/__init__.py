"""External Source connectors.

Each connector adapts one provider into `sai.cognition.source.SourceEnvelope`
and stops there. Nothing provider-shaped is allowed downstream of an adapter,
and no connector writes back to its provider.
"""
