"""Tests for check_fcst_grid_dx() in setup.py, which requires workflow.FCST_GRID_DX (the
forecast grid spacing) whenever a Gaussian smoother in the workflow uses it."""

import unittest

from setup import check_fcst_grid_dx


def make_config(dx=None, nmep=False, nmep_method="GAUSSIAN", eas=False,
                regrid_method="MAXGAUSS"):
    """Return a minimal experiment config, as a dict, with the settings that
    check_fcst_grid_dx() reads."""
    return {
        "workflow": {"FCST_GRID_DX": dx},
        "ensemble": {"NMEP": {"FLAG_NMEP": nmep, "METHOD": nmep_method},
                     "EAS": {"FLAG_EAS": eas}},
        "regriddataplane": {"REGRID_METHOD": regrid_method},
    }


class TestCheckFcstGridDx(unittest.TestCase):
    """Tests of check_fcst_grid_dx()."""

    def test_not_needed(self):
        """Without any Gaussian smoother, FCST_GRID_DX may be left unset."""
        check_fcst_grid_dx(make_config(), True, False)
        check_fcst_grid_dx(make_config(nmep=True, nmep_method="NEAREST"), True, False)
        check_fcst_grid_dx(make_config(regrid_method="BILIN"), False, True)

    def test_tasks_not_in_workflow(self):
        """The smoothers count only if their tasks are in the workflow."""
        check_fcst_grid_dx(make_config(nmep=True, eas=True), False, False)

    def test_required(self):
        """Each Gaussian smoother requires FCST_GRID_DX, and is named in the error."""
        cases = (
            (make_config(nmep=True), True, False, "ensemble:NMEP"),
            (make_config(nmep=True, nmep_method="maxgauss"), True, False, "ensemble:NMEP"),
            (make_config(eas=True), True, False, "ensemble:EAS"),
            (make_config(), False, True, "regriddataplane"),
        )
        for config, genensprod, regrid, name in cases:
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, f"(?s)FCST_GRID_DX.*{name}"):
                    check_fcst_grid_dx(config, genensprod, regrid)

    def test_set(self):
        """With FCST_GRID_DX set, every smoother passes."""
        check_fcst_grid_dx(make_config(dx=3, nmep=True, eas=True), True, True)
        check_fcst_grid_dx(make_config(dx=2.5, eas=True), True, False)

    def test_invalid(self):
        """FCST_GRID_DX must be a positive number, even where no smoother needs it."""
        for dx in (0, -3, "3", True):
            with self.subTest(dx=dx):
                with self.assertRaisesRegex(ValueError, "positive number"):
                    check_fcst_grid_dx(make_config(dx=dx), False, False)


if __name__ == "__main__":
    unittest.main()
