"""Online hybrid analysis: the verified local model first, a free cloud model only when needed.

Every complaint is classified by the local model (unlimited, no network). It is sent to a cloud
model only when the local result is uncertain (issue confidence below a threshold) or serious
(high or critical severity). Cloud providers are tried in order, each within its own free tier;
if all are unavailable or return an invalid result, the local result is kept. This keeps cloud
usage to a fraction of traffic without extra accounts or keys. Online mode only.
"""
from backend.intelligence import ModelUnavailable, Prediction

SERIOUS = ('high', 'critical')


class HybridEngine:
    provider = 'hybrid'  # the stored prediction records which provider actually answered

    def __init__(self, local, clouds, taxonomy, threshold=0.7):
        if local is None and not clouds:
            raise ValueError('Hybrid analysis needs a local model or a cloud provider')
        self.local, self.clouds, self.threshold = local, list(clouds), float(threshold)
        self.taxonomy = set(taxonomy)

    def analyze(self, text):
        return self.analyze_feedback(text, {})

    def _cloud(self, text, payload):
        for cloud in self.clouds:
            try:
                result = cloud.analyze_feedback(text, payload)
                Prediction.model_validate({**result, 'provider': cloud.provider}).validate_against(text, self.taxonomy)
                return {**result, 'provider': cloud.provider}
            except ModelUnavailable:
                continue  # quota or outage: try the next free provider
            except Exception:
                continue  # unparseable, invented category or paraphrased quote: never published
        return None

    def analyze_feedback(self, text, payload):
        if self.local is None:
            result = self._cloud(text, payload)
            if result is None:
                raise ModelUnavailable('No cloud analysis provider available')
            return {**result, 'routing': 'cloud_only'}
        local = self.local.analyze_feedback(text, payload)
        local = local.model_dump() if isinstance(local, Prediction) else dict(local)
        reason = ('low_confidence' if local['confidence'] < self.threshold
                  else 'serious' if local['severity'] in SERIOUS else None)
        if reason:
            result = self._cloud(text, payload)
            if result is not None:
                return {**result, 'routing': 'cloud_' + reason}
            return {**local, 'provider': 'local', 'routing': 'local_cloud_unavailable'}
        return {**local, 'provider': 'local', 'routing': 'local_confident'}
