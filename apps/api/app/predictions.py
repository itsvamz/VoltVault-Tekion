"""Saved predictions (docs/semifinal/HANDOVER_SNEHA.md, "Saving a prediction")."""

import uuid

from .store import now, put

FIELDS = {"model", "model_version", "dataset_version", "inputs", "estimate", "low", "high", "coverage", "extra"}


def record(s, dealer, vehicle_id, outputs):
    """Save model outputs for one car and return their new ids. Never changed afterwards."""
    ids, at = [], now()
    for output in outputs:
        if set(output) != FIELDS:
            raise ValueError(f"A prediction needs exactly these fields: {', '.join(sorted(FIELDS))}")
        id = str(uuid.uuid4())
        put(s, "prediction", id, {"id": id, "vehicle": vehicle_id, "predicted_at": at, **output}, dealer)
        ids.append(id)
    return ids
