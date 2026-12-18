"""Rama panel-nuevo (18 dic): el Resumen y el menú del panel cambian por los de la agencia. Estas pruebas miran el
Resumen y el menú de antes; las nuevas están en test_platform.py (test_agency_*)."""
import pytest

OLD_PANEL = {"test_admin_menu_groups_and_search", "test_admin_summary_stats_chart", "test_resumen_periodos",
             "test_resumen_graficas_para_probar", "test_landing_lead_from_clipprofit_es", "test_tech_deletes_own_real_clipper_data"}


def pytest_collection_modifyitems(config, items):
    for it in items:
        if it.name in OLD_PANEL:
            it.add_marker(pytest.mark.skip(reason="panel nuevo: el Resumen y el menú de antes ya no existen"))
