"""Company adapter capabilities shared by validation, discovery and the dashboard."""

from dataclasses import dataclass
from typing import Literal

AVATURE_BOARD = r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]+/(?:[A-Za-z0-9_-]+/){1,3}"


@dataclass(frozen=True)
class CompanyAdapter:
    description_mode: Literal["inline", "separate", "metadata"]
    candidates: bool = True
    region: bool = False
    facets: bool = False

    @property
    def fields(self):
        fields = ["board", "max_results"]
        if self.candidates:
            fields.append("max_candidates")
        if self.region:
            fields.append("region")
        if self.facets:
            fields.append("facets")
        return fields


COMPANY_ADAPTERS = {
    "greenhouse": CompanyAdapter("separate"),
    "lever": CompanyAdapter("inline", candidates=False, region=True),
    "ashby": CompanyAdapter("inline", candidates=False),
    "recruitee": CompanyAdapter("inline"),
    "dvinci": CompanyAdapter("inline"),
    "successfactors": CompanyAdapter("inline"),
    "google_careers": CompanyAdapter("inline", candidates=False),
    "softgarden": CompanyAdapter("separate"),
    "avature": CompanyAdapter("separate"),
    "phenom": CompanyAdapter("separate"),
    "radancy": CompanyAdapter("separate"),
    "suxess": CompanyAdapter("separate"),
    "typo3": CompanyAdapter("separate"),
    "personio": CompanyAdapter("inline"),
    "teamtailor": CompanyAdapter("inline"),
    "workable": CompanyAdapter("inline"),
    "breezy": CompanyAdapter("metadata"),
    "smartrecruiters": CompanyAdapter("separate"),
    "bamboohr": CompanyAdapter("separate"),
    "rippling": CompanyAdapter("separate"),
    "workday": CompanyAdapter("separate", facets=True),
    "oracle": CompanyAdapter("separate"),
    "joincom": CompanyAdapter("separate"),
}
COMPANY_KINDS = tuple(COMPANY_ADAPTERS)
