from __future__ import annotations

import re

from .models import ClassifiedLocation, LocationRecord

OWNER_GRANNGARDEN = "Granngården"
OWNER_MESTERGRUPPEN = "Mestergruppen"
OWNER_EXCLUDED = "Exkluderad"

ZONE_A = "A"
ZONE_GRAV = "Grav"
ZONE_BRAND = "Brand"
ZONE_EH = "EH"
ZONE_SK = "SK"
ZONE_KAM = "KAM"
ZONE_UTE = "UTE"
ZONE_UNCLASSIFIED = "Ej klassad"

STORAGE_VANLIG = "Vanlig"
STORAGE_HYLL = "Hyllplats"
STORAGE_KRATTA = "Krattplats"
STORAGE_NA = "Ej tillämpligt"

OWNER_ORDER = [OWNER_GRANNGARDEN, OWNER_MESTERGRUPPEN, OWNER_EXCLUDED]
ZONE_ORDER = [
    ZONE_A,
    ZONE_SK,
    ZONE_BRAND,
    ZONE_GRAV,
    ZONE_KAM,
    ZONE_UTE,
    ZONE_EH,
    ZONE_UNCLASSIFIED,
]
STORAGE_ORDER = [STORAGE_VANLIG, STORAGE_HYLL, STORAGE_KRATTA, STORAGE_NA]

_AA_KRATTA_RE = re.compile(r"^AA(0[3-9]|1[0-4])[A-Z]$")
_AA_GRAVITATION_RE = re.compile(r"^AA(2[3-9]|[3-5][0-9]|6[0-9])$")
_AA_VANLIG_RE = re.compile(r"^AA(1[5-9]|2[0-2]|7[0-5])$")


def _has_trailing_letter(location_code: str) -> bool:
    return bool(location_code) and location_code[-1].isalpha()


def _build_result(
    record: LocationRecord,
    *,
    owner_group: str,
    zone: str,
    storage_form: str,
    included: bool,
    exclude_reason: str,
    rule_id: str,
) -> ClassifiedLocation:
    return ClassifiedLocation(
        record=record,
        owner_group=owner_group,
        zone=zone,
        storage_form=storage_form,
        included=included,
        exclude_reason=exclude_reason,
        rule_id=rule_id,
    )


def classify_location(record: LocationRecord) -> ClassifiedLocation:
    location_code = record.lagerplats.strip().upper()

    if location_code.startswith("BA"):
        return _build_result(
            record,
            owner_group=OWNER_EXCLUDED,
            zone=ZONE_UNCLASSIFIED,
            storage_form=STORAGE_NA,
            included=False,
            exclude_reason="BA-prefix exkluderas",
            rule_id="EXCLUDE_BA",
        )

    if _AA_KRATTA_RE.match(location_code):
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_A,
            storage_form=STORAGE_KRATTA,
            included=True,
            exclude_reason="",
            rule_id="GG_AA_KRATTA",
        )

    if _AA_GRAVITATION_RE.match(location_code):
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_GRAV,
            storage_form=STORAGE_NA,
            included=True,
            exclude_reason="",
            rule_id="GG_AA_GRAVITATION",
        )

    if _AA_VANLIG_RE.match(location_code):
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_A,
            storage_form=STORAGE_NA,
            included=True,
            exclude_reason="",
            rule_id="GG_AA_VANLIG",
        )

    if location_code.startswith("ZBRAND") or location_code.startswith("EXPLO"):
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_BRAND,
            storage_form=STORAGE_NA,
            included=True,
            exclude_reason="",
            rule_id="GG_BRAND_SPECIAL",
        )

    if location_code.startswith("BN"):
        storage_form = STORAGE_HYLL if _has_trailing_letter(location_code) else STORAGE_VANLIG
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_EH,
            storage_form=storage_form,
            included=True,
            exclude_reason="",
            rule_id="GG_BN_EHANDEL",
        )

    if location_code.startswith(("BO", "BP", "BQ")):
        storage_form = STORAGE_HYLL if _has_trailing_letter(location_code) else STORAGE_VANLIG
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_SK,
            storage_form=storage_form,
            included=True,
            exclude_reason="",
            rule_id="GG_B_SKRYMMANDE",
        )

    if location_code.startswith("SK"):
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_SK,
            storage_form=STORAGE_NA,
            included=True,
            exclude_reason="",
            rule_id="GG_SK_SKRYMMANDE",
        )

    if location_code.startswith("KAM"):
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_KAM,
            storage_form=STORAGE_NA,
            included=True,
            exclude_reason="",
            rule_id="GG_KAM_KAMPANJ",
        )

    if location_code.startswith("UTE"):
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_UTE,
            storage_form=STORAGE_NA,
            included=True,
            exclude_reason="",
            rule_id="GG_UTE_PALLTAK",
        )

    if location_code.startswith("B"):
        storage_form = STORAGE_HYLL if _has_trailing_letter(location_code) else STORAGE_VANLIG
        return _build_result(
            record,
            owner_group=OWNER_GRANNGARDEN,
            zone=ZONE_A,
            storage_form=storage_form,
            included=True,
            exclude_reason="",
            rule_id="GG_B_VANLIG",
        )

    if location_code.startswith(("M1BR", "M2BR", "MBR")):
        storage_form = STORAGE_HYLL if _has_trailing_letter(location_code) else STORAGE_VANLIG
        return _build_result(
            record,
            owner_group=OWNER_MESTERGRUPPEN,
            zone=ZONE_BRAND,
            storage_form=storage_form,
            included=True,
            exclude_reason="",
            rule_id="MG_BRAND",
        )

    if location_code.startswith(("MGOLV", "MLIST")):
        storage_form = STORAGE_HYLL if _has_trailing_letter(location_code) else STORAGE_VANLIG
        return _build_result(
            record,
            owner_group=OWNER_MESTERGRUPPEN,
            zone=ZONE_SK,
            storage_form=storage_form,
            included=True,
            exclude_reason="",
            rule_id="MG_SKRYMMANDE",
        )

    if location_code.startswith("L"):
        storage_form = STORAGE_HYLL if _has_trailing_letter(location_code) else STORAGE_VANLIG
        return _build_result(
            record,
            owner_group=OWNER_MESTERGRUPPEN,
            zone=ZONE_A,
            storage_form=storage_form,
            included=True,
            exclude_reason="",
            rule_id="MG_L_VANLIG",
        )

    return _build_result(
        record,
        owner_group=OWNER_EXCLUDED,
        zone=ZONE_UNCLASSIFIED,
        storage_form=STORAGE_NA,
        included=False,
        exclude_reason="Ingen matchande regel",
        rule_id="EXCLUDE_UNMATCHED",
    )
