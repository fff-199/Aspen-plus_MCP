# Three-Phase VLLE, Tray Hydraulics & Rate-Based (`RateSep`) Engineering Guide

> Clean-room specialist reference covering (1) 3-phase VLLE & internal decanters,
> (2) Bennett-83 / Fair-61 tray hydraulics & 5-boundary operating envelopes, and
> (3) RateSep non-equilibrium mass/heat transfer & fast liquid-film reactive absorption.

---

## Part 1 — Three-Phase VLLE & Reactive Distillation with Internal Decanters

### 1.1 Thermodynamic Stability & 3-Phase `MESH` Formulation
On a 3-phase stage $j$ (vapor $V$, organic/light liquid $L_1$, aqueous/heavy liquid $L_2$), fugacity equality holds across all three phases:
$$f_{i,j}^V = f_{i,j}^{L_1} = f_{i,j}^{L_2}, \qquad K_{L_2-L_1,i,j} = \frac{x_{2,i,j}}{x_{1,i,j}} = \frac{\gamma_{1,i,j}(\mathbf{x}_1, T)}{\gamma_{2,i,j}(\mathbf{x}_2, T)}$$
Phase splitting is triggered by **Michelsen's Tangent Plane Distance (TPD)** stability test:
$$D(\mathbf{w}) = 1 + \sum_{i=1}^{C} w_i \left(\ln w_i + \ln\gamma_i(\mathbf{w}) - \ln x_i - \ln\gamma_i(\mathbf{x})\right)$$
If any trial composition $\mathbf{w}^*$ yields $D(\mathbf{w}^*) < 0$, the single liquid phase is unstable and splits into $L_1$ and $L_2$ with split fraction $\beta_j = L_{2,j} / (L_{1,j} + L_{2,j})$.
- **Why false homogeneous convergence ($L_2 = 0$) happens**: Without `L2-COMPS`, TPD initialization can stall in a local minimum ($D \ge 0$), missing the true phase split.
- **Thermodynamic hard rule (Dead-End #10)**: Never use `WILSON` for VLLE/LLE/decanters. Use `NRTL` or `UNIQUAC` with LLE-validated binary parameters (do not blindly reuse VLE-only BIPs for cold decanters).

### 1.2 Critical `DECANTERS` Syntax Trap: Return Fraction vs. Draw Fraction
In Aspen Plus `RadFrac`:
```aspen
DECANTERS 10 L1-SPEC=0.30 L2-SPEC=0.30
```
- **`L1-SPEC` and `L2-SPEC` are the fractions RETURNED to the column (to stage $j+1$)**—NOT the side-draw fractions!
- **Side-draw product fraction** $= 1.0 - \text{SPEC}$ (above: 70% of $L_1$ and 70% of $L_2$ are withdrawn as side product; 30% returns down the column to keep lower trays wetted).
- To withdraw 100% of $L_1$ as product and reflux 100% of $L_2$, write `L1-SPEC=0.0 L2-SPEC=1.0`.

### 1.3 Four Golden Prescriptions for 3-Phase VLLE Convergence
1. **Restrict 3-phase search stages (`L2-STAGES`)**: Exclude hot homogeneous reboiler/bottom stages (e.g., `L2-STAGES 1 18` on a 20-stage tower). This prevents spurious boundary chattering and speeds convergence by ~40%.
2. **Anchor the second liquid phase (`L2-COMPS`)**: Always specify the key phase-splitting species (e.g., `L2-COMPS H2O`) to guide TPD stability initialization.
3. **Mandatory `ALGORITHM=NEWTON` + small step floor**: Never use Inside-Out (`BOSTON-SULLIVAN`) on 3-phase columns. Set `ALGORITHM=NEWTON`, `NPHASE=3`, `TOLOL=1.0E-5`, `FMINFAC=1.0E-7`, and provide `T-EST` profiles across the phase-split zone.
4. **In-situ reactive distillation synergy**: Combining a heated bottom reaction zone (`REAC-STAGES` + `HOLD-UP`) with overhead/mid-column condensation + phase splitting continuously removes low-boiling products/water, shifting reversible equilibrium (Le Chatelier) toward near-100% conversion.

### 1.4 Verified 3-Phase Reactive Distillation `.inp` Template
```aspen
BLOCK COLUMN RADFRAC
    PARAM NSTAGE=20 ALGORITHM=NEWTON MAXOL=30 TOLOL=1.0E-5 FMINFAC=1.0E-7 NPHASE=3 DAMPING=NONE
    COL-CONFIG CONDENSER=TOTAL
    FEEDS FEED1 20 ON-STAGE / FEED2 20 ON-STAGE
    PRODUCTS RECYCLE 1 L / BTM 20 L / SIDE 10 L
    P-SPEC 1 1.013
    COL-SPECS MOLE-B=0.0 MOLE-RR=45.0
    DECANTERS 10 L1-SPEC=0.30 L2-SPEC=0.30
    L2-COMPS H2O
    L2-STAGES 1 18
    REAC-STAGES 20 20 RX-ESTER
    HOLD-UP 20 20 VOL-LHLDP=1.0
    T-EST 1 65.0 / 18 118.0 / 19 122.0 / 20 130.0
```

---

## Part 2 — Tray Hydraulics (Bennett-1983 & Fair-1961) & Five-Boundary Operating Envelope

### 2.1 Published Correlations
- **Bennett, Agrawal & Cook (1983, *AIChE J.* 29(3):434)** clear liquid height on sieve trays:
  $$\phi_e = \exp\left(-12.55\, K_s^{0.91}\right), \qquad C = 0.50 + 0.438 \exp(-137.8\, h_w)$$
  $$h_{ow} = C \left(\frac{q_L}{L_w \phi_e}\right)^{2/3}, \qquad h_{cl} = \phi_e (h_w + h_{ow})$$
  where $K_s = u_a \sqrt{\rho_V / (\rho_L - \rho_V)}$ is the capacity parameter. Note that in reactive trays, $V_{\text{rxn},j} = A_{a,j} h_{cl,j}$ directly controls liquid residence time.
- **Fair (1961)** jet flooding capacity:
  $$u_{\text{flood}} = C_{sb}(F_{lv}, H_s, \sigma) \sqrt{\frac{\rho_L - \rho_V}{\rho_V}}, \qquad F_{lv} = \frac{L}{V}\sqrt{\frac{\rho_V}{\rho_L}}$$

### 2.2 Official `RadFrac` Hydraulics Input Syntax
```aspen
; Mode 1 — Auto-sizing (compute column diameter for 80% jet flood cap)
TRAY-SIZE 1 2 11 SIEVE NPASS=1 TRAY-SPACE=0.6096 FLOOD-FAC=0.80

; Mode 2 — Detailed rating (check per-stage margins at fixed diameter)
TRAY-RATE 1 2 11 SIEVE NPASS=1 DIAM=1.20 TRAY-SPACE=0.6096 WEIR-HT=0.0508
```
*Data-integrity rule*: Hydraulics verdicts (`% Jet Flood`, `in_safe_envelope`) are only valid when actual tray geometry and vapor/liquid volumetric flows are present in `.rep` or passed explicitly (`aspen_diag_hydraulics` returns `INSUFFICIENT_DATA` with explicit `assumptions` whenever geometry/flows are absent).

### 2.3 Five Hydraulic Failure Boundaries & Debottlenecking Prescriptions

| # | Boundary | Physical Mechanism & Criterion | Primary Remedy |
|---|---|---|---|
| **1** | **Jet Flooding** | Vapor drag entrains liquid to tray above ($Q_V \le 0.80\, Q_{V,\text{flood}}$) | Increase fractional hole area ($0.10 \to 0.12\text{–}0.14$), enlarge diameter $D$ (+10% $D$ cuts velocity by 17.3%), or lower reflux ratio |
| **2** | **Downcomer Backup** | Froth height $h_{dc}/\phi_{dc} = (h_d + h_{cl} + h_{ow} + h_{ud})/\phi_{dc} \le 0.50(H_s + h_w)$ | Increase tray spacing $H_s$ ($0.45 \to 0.60\text{ m}$), switch `NPASS=1` $\to$ `2` when $q_L/L_w > 60\text{ m}^3/(\text{h}\cdot\text{m})$, raise under-downcomer clearance |
| **3** | **Downcomer Choke** | Downcomer clear-liquid velocity exceeds $0.15\text{–}0.18\text{ m/s}$ (vapor disengagement fails) | Widen downcomer area fraction $A_d/A_t$ or add passes (`NPASS=2`) |
| **4** | **Weeping / Dumping** | Hole kinetic factor $F_h = u_h \sqrt{\rho_V}$ too low to hold liquid on tray | Switch sieve trays (turndown ~2–2.5) to movable **valve trays** (turndown ~3–4), or reduce hole diameter |
| **5** | **Excessive Entrainment** | Entrainment fraction $\psi = e / (L + e) \le 0.10$ | Keep operating point comfortably inside 80% jet flood envelope; watch the feed stage (typically the hydraulic bottleneck) |

- **Internals selection rule of thumb**: Sieve trays = low cost, stable loads; Valve trays = widest turndown (3–4:1); Structured packing = ultra-low pressure drop (30–80 Pa/stage, ~1/10 of trays), essential for vacuum and heat-sensitive separations.

---

## Part 3 — Rate-Based Non-Equilibrium Distillation (`RateSep`)

### 3.1 `EQ` (`MESH`) vs. `NEQ` (`MERQ`) Physics
- Equilibrium stages assume bulk equilibrium ($y_i = K_i x_i$) and identical phase temperatures ($T_j^V = T_j^L$).
- Rate-based (`RateSep`) assumes phase equilibrium **only at the zero-thickness phase interface** ($y_i^I = K_i^I x_i^I$), solving separate bulk vapor and liquid energy/material balances coupled via:
  - **Maxwell-Stefan multicomponent mass transfer** across vapor and liquid boundary films (incorporating thermodynamic non-ideality factor $[\Gamma_{i,k}]$);
  - **Chilton-Colburn heat-mass transfer analogy**: $h = \bar{k}\, c_t\, C_p\, \text{Le}^{2/3}$, where $\text{Le} = \lambda / (c_t C_p \bar{D})$;
  - **Film reaction-diffusion discretization (`DISCRXN`)** for fast chemical absorption.

### 3.2 Mandatory Internals-to-Correlation Pairing (Never Cross-Mix!)

| Internal Type | Mass-Transfer (`MTRFC-*`) | Interfacial Area (`INTFA-*`) | Holdup / $\Delta P$ |
|---|---|---|---|
| **Random Packing** (IMTP, Pall, Raschig) | `ONDA-68` or `BILLET-93` | `ONDA-68` or `BILLET-93` | `STICHLMAIR89` + `WALLIS` |
| **Structured Packing** (Mellapak, Flexipac, Sulzer) | `BRF-85` / `BRF-92` / `BILLET-93` | `BRF-85` / `BRF-92` / `BILLET-93` | `BRF-92` |
| **Sieve / Valve Trays** | `CHAN-FAIR-84` / `SCHEFFE-87` / `AICHE` | `CHAN-FAIR-84` / `SCHEFFE-87` | Bennett-83 hydraulics |

### 3.3 High-Hatta Fast Reactions & Temperature Bulge Physics
- **Why `LIQ-FILM=DISCRXN` is mandatory for amine/alkali acid-gas capture**:
  For $\text{CO}_2$–MEA absorption, the Hatta number $\text{Ha} = \sqrt{k_{\text{app}} D_{\text{CO}_2}^L} / k_L \gg 1$ (often $\text{Ha} \sim 50\text{–}100$). Even though the liquid boundary film accounts for only ~4% of total liquid holdup, **>98% of $\text{CO}_2$ conversion occurs inside that micron-thick film**. Using `NOFILM` or `FILM` underpredicts absorption by an order of magnitude. Always set `LIQ-FILM=DISCRXN`, `NLPOINTS=5..8`, `DISC-RATIO=3.0..5.0` (geometric clustering near the interface), and `RBRXN=0.8..0.9`.
- **Exothermic absorber temperature bulge ($T_L > T_V$)**:
  Because gas-film heat-transfer resistance accounts for >99% of sensible heat resistance, exothermic absorption heat cannot dissipate by sensible convection alone—it peaks inside the top/middle third of the column ($T_L > T_V$) and is carried away by water evaporation latent heat. If a severe bulge causes a local equilibrium pinch, add an intercooler/pumparound near the peak stage or refine axial stage height ($\Delta Z \le 0.3\text{ m}$).

### 3.4 Verified RateSep `.inp` Template (Warm-Start from Equilibrium First!)
Always converge the equilibrium `RADFRAC` model first, then enable `RATESEP-ENAB CALC-MODE=RIG-RATE`:
```aspen
BLOCK ABSORBER RADFRAC
    PARAM NSTAGE=20 ALGORITHM=STANDARD MAXOL=200 NPHASE=2 DAMPING=NONE
    COL-SPECS D:F=1.0
    FEEDS LEANIN 1 ON-STAGE / FLUEGAS 20 ON-STAGE
    PRODUCTS GASOUT 1 V / RICHOUT 20 L
    P-SPEC 1 101325.0
    REAC-STAGES 1 20 MEA-REA
    HOLD-UP 1 20 VOL-L=0.0015
    RATESEP-ENAB CALC-MODE=RIG-RATE
    RATESEP-PARA RBRXN=0.9 DISC-RATIO=5.0 RS-MAXIT=35
    SUBOBJECTS INTERNALS = P-1
    INTERNALS P-1 STAGE1=1 STAGE2=20 INTERNAL=PACKING SIZING=RATING &
        RATE-BASE=YES P-UPDATE=YES DIAM=0.427 LIQ-FILM=DISCRXN VAP-FILM=FILM &
        PACKTYPE=IMTP VENDOR=NORTON PACK-MAT=METAL PACK-SIZE="1.5-IN OR 38-MM" &
        MTRFC-CORP=ONDA-68 INTFA-CORP=ONDA-68 HOLDUP-CORP=STICHLMAIR89 &
        AREA-FACT=1.2 NLPOINTS=5 FLOW-MODEL=MIXED PACK-HT=6.1 DPMETH=WALLIS
    PACK-RATE 1 1 20 IMTP
    PACK-RATE2 1
    REPORT INT-PROFILE INT-AREA BULKRXN DIFF-COEFF MT-RATE MT-COEFF &
        HT-RATE HT-COEFF FILMRXN S-DIMLESS V-DIMLESS
```
