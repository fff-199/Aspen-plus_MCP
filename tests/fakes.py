"""In-memory FakeApwnDocument Mock COM for 100% cross-platform CI testing (Linux/macOS/Windows, 0 Aspen required)."""
from __future__ import annotations

from pathlib import Path
from typing import Any


class FakeElements:
    def __init__(self, children: dict[str, "FakeNode"]) -> None:
        self._children = children

    @property
    def Count(self) -> int:
        return len(self._children)

    def Item(self, idx: int) -> "FakeNode":
        keys = list(self._children.keys())
        return self._children[keys[idx]]

    def __iter__(self):
        return iter(self._children.values())

    def InsertRow(self, _dim: int, idx: int) -> None:
        key = str(idx)
        if key not in self._children:
            self._children[key] = FakeNode(key, None)


class FakeNode:
    def __init__(self, name: str, value: Any = None, unit: str = "") -> None:
        self.Name = name
        self._value = value
        self.UnitString = unit
        self._children: dict[str, FakeNode] = {}
        self._attrs: dict[int, Any] = {}

    def AttributeValue(self, attr_id: int) -> Any:
        return self._attrs.get(attr_id)

    def SetValueUnitAndBasis(self, value: Any, unit: str, _basis: Any = None) -> None:
        self._value = value
        self.UnitString = unit

    @property
    def Value(self) -> Any:
        if self._children and self._value is None:
            return len(self._children)
        return self._value

    @Value.setter
    def Value(self, v: Any) -> None:
        self._value = v

    @property
    def Elements(self) -> FakeElements:
        return FakeElements(self._children)

    def child(self, key: str, value: Any = None, unit: str = "") -> "FakeNode":
        if key not in self._children:
            self._children[key] = FakeNode(key, value, unit)
        return self._children[key]


class FakeTree:
    def __init__(self) -> None:
        self.root = FakeNode("Data")

    def set_path(self, path: str, value: Any = None, unit: str = "") -> FakeNode:
        parts = [p for p in path.strip("\\").split("\\") if p]
        if parts and parts[0] == "Data":
            parts = parts[1:]
        cur = self.root
        for i, part in enumerate(parts):
            is_last = i == len(parts) - 1
            cur = cur.child(part)
            if is_last:
                if value is not None:
                    cur.Value = value
                if unit:
                    cur.UnitString = unit
        return cur

    def FindNode(self, path: str) -> FakeNode | None:
        parts = [p for p in path.strip("\\").split("\\") if p]
        if parts and parts[0] == "Data":
            parts = parts[1:]
        cur = self.root
        for part in parts:
            if part not in cur._children:
                return None
            cur = cur._children[part]
        return cur


class FakeEngine:
    IsRunning: bool = False


class FakeApwnDocument:
    """Faithful in-memory Benzene-Toluene RadFrac COM simulation responding dynamically to BASIS_RR."""

    def __init__(self) -> None:
        self.Tree = FakeTree()
        self.Engine = FakeEngine()
        self.SuppressDialogs = False
        self.Visible = False
        self.loaded_path: str | None = None
        self.run_calls = 0
        self.reinit_calls = 0
        self._populate_default_model()

    def _populate_default_model(self) -> None:
        t = self.Tree
        # Components & property method
        t.set_path(r"\Data\Components\Specifications\Input\DBNAME\BENZENE", "BENZENE")
        t.set_path(r"\Data\Components\Specifications\Input\ANAME\BENZENE", "C6H6")
        t.set_path(r"\Data\Components\Specifications\Input\DBNAME\TOLUENE", "TOLUENE")
        t.set_path(r"\Data\Components\Specifications\Input\ANAME\TOLUENE", "C7H8")
        t.set_path(r"\Data\Properties\Specifications\Input\GOPSETNAME", "NRTL")
        t.set_path(r"\Data\Setup\Sim-Options\Input\PARADIGM", "SM")

        # Block C1 & ports (mirror real Aspen V14 COM: Value is "" and model type lives in AttributeValue(6))
        c1_node = t.set_path(r"\Data\Blocks\C1", "")
        c1_node._attrs[6] = "RadFrac"
        t.set_path(r"\Data\Blocks\C1\Input\BASIS_RR", 2.0)
        t.set_path(r"\Data\Blocks\C1\Input\MAXOL", 25)
        t.set_path(r"\Data\Blocks\C1\Input\ALGORITHM", "STANDARD")
        t.set_path(r"\Data\Blocks\C1\Ports\F(IN)\FEED", "")
        t.set_path(r"\Data\Blocks\C1\Ports\LD(OUT)\TOP", "")
        t.set_path(r"\Data\Blocks\C1\Ports\B(OUT)\BOT", "")

        # Stream ports (authoritative SOURCE / DEST)
        t.set_path(r"\Data\Streams\FEED\Ports\DEST\C1", "")
        t.set_path(r"\Data\Streams\TOP\Ports\SOURCE\C1", "")
        t.set_path(r"\Data\Streams\BOT\Ports\SOURCE\C1", "")

        # Analysis tool placeholder for dossier verification
        t.set_path(r"\Data\Model Analysis Tools\Sensitivity\S-RR", "")
        t.set_path(r"\Data\Results Summary\Run-Status\Output\PER_ERROR", 0)
        t.set_path(r"\Data\Results Summary\Run-Status\Output\UOSSTAT2", 8)
        self._update_physics()

    def _update_physics(self) -> None:
        t = self.Tree
        rr = float(t.FindNode(r"\Data\Blocks\C1\Input\BASIS_RR").Value or 2.0)
        # Physically monotonic separation vs reflux ratio with exact mass, atom, and energy closure!
        x_bz_top = min(0.995, 0.85 + 0.03 * rr)
        x_tol_top = 1.0 - x_bz_top
        n_feed, n_top, n_bot = 100.0, 48.0, 52.0
        n_bz_top = n_top * x_bz_top
        n_tol_top = n_top * x_tol_top
        n_bz_bot = 50.0 - n_bz_top
        n_tol_bot = 50.0 - n_tol_top
        x_bz_bot = n_bz_bot / n_bot
        x_tol_bot = n_tol_bot / n_bot

        mw_bz, mw_tol = 78.114, 92.141
        m_feed = 50.0 * mw_bz + 50.0 * mw_tol
        m_top = n_bz_top * mw_bz + n_tol_top * mw_tol
        m_bot = n_bz_bot * mw_bz + n_tol_bot * mw_tol

        # Energy closure in cal/sec: H_feed + (Q_cond + Q_reb) == H_top + H_bot
        h_feed = 368962.0
        q_reb = 180000.0 + 15000.0 * rr
        q_cond = -(q_reb + 90000.0)
        h_top = 120000.0
        h_bot = h_feed + q_reb + q_cond - h_top

        for s, temp, mf, nf, hf, xb, xt, nb, nt in (
            ("FEED", 95.0, m_feed, n_feed, h_feed, 0.5, 0.5, 50.0, 50.0),
            ("TOP", 81.5, m_top, n_top, h_top, x_bz_top, x_tol_top, n_bz_top, n_tol_top),
            ("BOT", 109.2, m_bot, n_bot, h_bot, x_bz_bot, x_tol_bot, n_bz_bot, n_tol_bot),
        ):
            base = rf"\Data\Streams\{s}\Output"
            t.set_path(rf"{base}\RES_TEMP", temp, "C")
            t.set_path(rf"{base}\RES_PRES", 1.01325, "bar")
            t.set_path(rf"{base}\VFRAC_OUT", 0.0)
            t.set_path(rf"{base}\TOT_FLOW\MIXED", nf, "kmol/hr")
            t.set_path(rf"{base}\MASSFLMX\MIXED", mf, "kg/hr")
            t.set_path(rf"{base}\HMX_FLOW\MIXED", hf, "cal/sec")
            t.set_path(rf"{base}\MOLEFRAC\MIXED\BENZENE", xb)
            t.set_path(rf"{base}\MOLEFRAC\MIXED\TOLUENE", xt)
            t.set_path(rf"{base}\MOLEFLOW\MIXED\BENZENE", nb, "kmol/hr")
            t.set_path(rf"{base}\MOLEFLOW\MIXED\TOLUENE", nt, "kmol/hr")
            t.set_path(rf"{base}\MASSFLOW\MIXED\BENZENE", nb * mw_bz, "kg/hr")
            t.set_path(rf"{base}\MASSFLOW\MIXED\TOLUENE", nt * mw_tol, "kg/hr")

        t.set_path(r"\Data\Blocks\C1\Output\BLKSTAT", 0)
        t.set_path(r"\Data\Blocks\C1\Output\COND_DUTY", q_cond, "cal/sec")
        t.set_path(r"\Data\Blocks\C1\Output\REB_DUTY", q_reb, "cal/sec")
        t.set_path(r"\Data\Blocks\C1\Output\MOLE_D", n_top, "kmol/hr")
        t.set_path(r"\Data\Blocks\C1\Output\MOLE_B", n_bot, "kmol/hr")
        t.set_path(r"\Data\Blocks\C1\Output\MOLE_RR", rr)
        for stg in range(1, 13):
            t.set_path(rf"\Data\Blocks\C1\Output\B_TEMP\{stg}", 81.5 + (stg - 1) * 2.5, "C")
            t.set_path(rf"\Data\Blocks\C1\Output\B_PRES\{stg}", 1.01325, "bar")

    def InitFromFile2(self, path: str) -> None:
        self.loaded_path = path

    def Reinit(self) -> None:
        self.reinit_calls += 1

    def Run2(self) -> None:
        self.run_calls += 1
        self._update_physics()

    def Export(self, export_type: int, dest_path: str) -> None:
        p = Path(dest_path)
        rr = float(self.Tree.FindNode(r"\Data\Blocks\C1\Input\BASIS_RR").Value or 2.0)
        if export_type == 2:
            stage_lines = [
                "*** PROFILES ***",
                "STAGE   TEMPERATURE   PRESSURE     HEAT DUTY    LIQUID FLOW   VAPOR FLOW",
                "           C            BAR         CAL/SEC       KMOL/HR      KMOL/HR",
                "    1     81.500       1.01325     -296580.0       96.000       0.000",
                "    2     84.000       1.01325                     96.000     144.000",
                "    3     86.500       1.01325                     96.000     144.000",
                "    4     89.000       1.01325                     96.000     144.000",
                "    5     91.500       1.01325                     96.000     144.000",
                "    6     94.000       1.01325                    196.000     144.000",
                "ASPEN PLUS   VER: 40.0   12/12/2026   PAGE 5",
                "BLOCK: C1  MODEL: RADFRAC",
                "STAGE   TEMPERATURE   PRESSURE     HEAT DUTY    LIQUID FLOW   VAPOR FLOW",
                "    7     96.500       1.01325                    196.000     144.000",
                "    8     99.000       1.01325                    196.000     144.000",
                "    9    101.500       1.01325                    196.000     144.000",
                "   10    104.000       1.01325                    196.000     144.000",
                "   11    106.500       1.01325                    196.000     144.000",
                "   12    109.200       1.01325      206626.0       52.000     144.000",
                "*** MASS AND ENERGY BALANCE ***",
            ]
            p.write_text(
                "BLOCK: C1  MODEL: RADFRAC\n"
                "NUMBER OF STAGES 12\n"
                f"MOLE REFLUX RATIO {rr}\n"
                "DISTILLATE RATE KMOL/HR 48.0\n"
                "CONDENSER / TOP STAGE HEAT DUTY CAL/SEC -296580.0\n"
                "REBOILER / BOTTOM STAGE HEAT DUTY CAL/SEC 206626.0\n"
                + "\n".join(stage_lines)
                + "\nSIMULATION CALCULATIONS COMPLETED NORMALLY\n",
                encoding="utf-8",
            )
        else:
            p.write_text(
                "DYNAMICS RESULTS=ON\nIN-UNITS MET\nPROPERTIES NRTL\n"
                f"BLOCK C1 RADFRAC\n    COL-SPECS MOLE-D=48.0 MOLE-RR={rr}\n;\n",
                encoding="utf-8",
            )

    def SaveAs(self, dest_path: str) -> None:
        Path(dest_path).write_text("; Mock Aspen Backup Archive\n", encoding="utf-8")

    def Close(self) -> None:
        pass

    def Quit(self) -> None:
        pass
