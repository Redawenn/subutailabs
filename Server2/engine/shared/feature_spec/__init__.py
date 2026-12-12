"""Model training default ablation config."""

from typing import List

# Default train-time exclusion list.
# The feature universe now comes from the runtime/manifest, so no static feature
# list is kept here; only the default ablation preferences are.
TRAIN_ABLATION_EXCLUDE_FEATURES_5M: List[str] = []
