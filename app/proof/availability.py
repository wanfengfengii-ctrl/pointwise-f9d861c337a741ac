from dataclasses import dataclass

from app.spec.references import SIDES
from .fit import StyleFit


@dataclass(frozen=True)
class ProofAvailability:
    fits: dict[str, dict[str, dict]]

    def supports_both(self, style: str) -> bool:
        return all(self.fits[side].get(style, {}).get('available', False) for side in SIDES)

    def page_styles(self, side: str) -> list[str]:
        return sorted(name for name, fit in self.fits[side].items() if fit['available'])


def build_availability(results: dict[str, list[StyleFit]]) -> ProofAvailability:
    return ProofAvailability({
        side: {fit.profile.name: fit.snapshot() for fit in results[side]}
        for side in SIDES
    })
