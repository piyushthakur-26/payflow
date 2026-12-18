import os

# The A2A SDK's legacy built-in tracing is deprecated and warns on import; PayFlow traces with Langfuse instead. Set
# here because it must happen before the SDK is first imported.
os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")
