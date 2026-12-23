"""Queue topic names shared by the producers and the worker (contracts R12)."""

# Payload is exactly {"report_id": "<uuid>"}, dedupe_key is str(report_id).
EXTRACT_REPORT_TOPIC = "extract_report"
