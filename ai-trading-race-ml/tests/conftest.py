"""Suite-wide settings: tests always build indexes with the offline hash embedding."""

import os

# A developer shell may select the semantic provider for new builds; the suite pins the
# deterministic offline baseline (fastembed tests opt in explicitly).
os.environ.pop("FI_RESEARCH_EMBEDDING", None)
os.environ.pop("ML_SERVICE_EVIDENCE_EMBEDDING", None)
