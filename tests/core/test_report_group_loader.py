from __future__ import annotations

import json

import pytest

from core.config.report_group_loader import (
    ReportGroupManifestError,
    load_report_group_manifest,
    load_report_groups,
    report_group_catalog,
    select_report_group,
)


EXPECTED_GROUPS = {
    "adf",
    "app_estoque",
    "bot_zap",
    "botzapfechamento",
    "cora_critica",
    "cora_estoque",
    "estoque",
    "fluxo_caixa",
    "giro",
    "inadimplencia",
    "liga_entrega",
    "liga_entrega_fechamento",
    "nfs_incentivo",
    "obz",
    "outros",
    "relatorios",
}


def test_loads_all_repository_report_groups_without_importing_manifests():
    groups = load_report_groups()

    assert set(groups) == EXPECTED_GROUPS
    assert groups["outros"].routine_ids == (
        "020220_AUDITOOL",
        "020220_RECOLHAS",
    )
    assert groups["fluxo_caixa"].output_folders == (
        "140501",
        "140506",
        "120606",
        "020502 fluxo de caixa",
        "150501 fluxo de caixa",
    )
    assert groups["bot_zap"].output_folders == (
        "012012 bot",
        "120601 bot",
        "020220 bot",
        "0105070402 bot",
        "030206 bot",
        "030111 bot",
        "031702 bot",
        "020304 bot",
        "031120 bot",
        "03114902 bot",
        "030237 bot",
    )
    assert groups["giro"].routine_ids == ("030237_GIRO", "020220_GIRO")
    assert groups["app_estoque"].routine_ids == ("020502_APP_ESTOQUE", "030509_APP_ESTOQUE", "030519_APP_ESTOQUE", "031805_APP_ESTOQUE", "021103_APP_ESTOQUE")
    assert groups["app_estoque"].output_folders == ("02.05.02", "03.05.09", "03.05.19", "03.18.05", "02.11.03")
    assert groups["liga_entrega"].routine_ids == (
        "030224_RESUMO_LIGA",
        "030805_LIGA",
        "1706_BI_INDICADORES",
        "030224_MOTORISTA_LIGA",
        "030224_AJUDANTE_LIGA",
        "031120_BOT",
        "031129_LIGA",
        "03114902_BOT",
        "030237",
    )
    assert groups["liga_entrega"].output_folders == (
        "03.02.24/Resumo",
        "03.08.05",
        "17.06",
        "03.02.24/Motorista",
        "03.02.24/Ajudante",
        "03.11.20",
        "03.11.29",
        "03.11.49.02",
        "03.02.37 - Entregas",
    )
    assert groups["liga_entrega_fechamento"].routine_ids == (
        "030224_RESUMO_LIGA",
        "030224_MOTORISTA_LIGA",
        "030224_AJUDANTE_LIGA",
        "1706_BI_INDICADORES",
        "031120_BOT",
        "031129_LIGA",
        "03114902_BOT",
        "03114902_MENSAL_LIGA",
        "030237",
    )
    assert groups["botzapfechamento"].routine_ids == (
        "0513",
        "120616",
        "120601",
        "0512",
        "150501",
        "030237",
        "020220",
        "140506",
        "120606",
        "020502_FLUXO_DE_CAIXA",
        "150501_FLUXO_DE_CAIXA",
    )
    assert groups["botzapfechamento"].output_folders == (
        "0513",
        "120616",
        "120601",
        "0512",
        "150501",
        "030237",
        "020220",
        "140506",
        "120606",
        "020502 fluxo de caixa",
        "150501 fluxo de caixa",
    )
    assert groups["relatorios"].routine_ids == (
        "0513",
        "120616",
        "120601",
        "0512",
        "150501",
        "030237",
        "020220_AUDITOOL",
        "020220_RECOLHAS",
        "030237_GIRO",
        "020220_GIRO",
        "030237_ESTOQUE",
        "020502",
        "140506",
        "120606",
        "020502_FLUXO_DE_CAIXA",
        "150501_FLUXO_DE_CAIXA",
        "120601_BOT",
        "020220_BOT",
        "0105070402_BOT",
        "030206_BOT",
        "030111_BOT",
        "031702_BOT",
        "020304_BOT",
        "031120_BOT",
        "03114902_BOT",
    )


def test_selects_requested_routines_in_requested_order():
    groups = load_report_groups()

    group, routines = select_report_group(
        groups,
        "fluxo_caixa",
        ["120606", "140506"],
    )

    assert group.key == "fluxo_caixa"
    assert [routine.id for routine in routines] == ["120606", "140506"]


def test_rejects_non_literal_manifest_without_executing_it(tmp_path):
    marker = tmp_path / "executed.txt"
    manifest = tmp_path / "malicioso.py"
    manifest.write_text(
        "REPORT_GROUP = __import__('pathlib').Path("
        + repr(str(marker))
        + ").write_text('executed')\n",
        encoding="utf-8",
    )

    with pytest.raises(ReportGroupManifestError, match="literal Python"):
        load_report_group_manifest(manifest)

    assert not marker.exists()


def test_rejects_duplicate_routine_ids(tmp_path):
    manifest = tmp_path / "duplicado.py"
    manifest.write_text(
        """
REPORT_GROUP = {
    "key": "duplicado",
    "name": "Duplicado",
    "description": "Teste",
    "routines": [
        {"id": "020220", "name": "A", "output_folders": ["A"]},
        {"id": "020220", "name": "B", "output_folders": ["B"]},
    ],
}
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ReportGroupManifestError, match="rotina duplicada"):
        load_report_group_manifest(manifest)


def test_catalog_is_json_serializable():
    catalog = report_group_catalog()

    encoded = json.dumps(catalog)

    assert '"report_groups"' in encoded
