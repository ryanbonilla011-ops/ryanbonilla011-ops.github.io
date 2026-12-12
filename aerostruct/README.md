# AeroStruct | Regional Aircraft Fuselage Structural Mass Optimization

**Ryan Bonilla Ortega · Western Michigan University · Fall 2026**

Individual academic engineering project using Abaqus/CAE, finite element analysis, analytical structural mechanics and AI-assisted Python scripting.

![Final optimized fuselage: static stress contour](assets/fuselage.webp)

## Results

| Metric | Reported value |
|---|---:|
| Baseline modeled mass | 698.083 kg |
| Optimized modeled mass | 548.285 kg |
| Mass saved | 149.798 kg (21.46%) |
| Physical finite elements | 240,908 |
| Provisional yield factor of safety | 1.5494 |
| First positive linear buckling factor | 2.3725 |
| Maximum evaluated relative floor-panel deflection (local seat) | 4.7094 mm |
| Sampled ovalization | 0.3884% |
| First prestressed natural frequency | 21.167 Hz |

Four regional analytical–FEA stress differences in the final V2 model range from 0.763% to 2.869% (report Table 33).

## Methodology

1. Define a 6.096 m long, 3 m diameter semi-monocoque fuselage segment with 32-seat layout.
2. Develop shell and beam models and apply operational loads, linear buckling, local seat loading and prestressed modal analysis.
3. Evaluate four baseline skin mesh sizes (100, 50, 25 and 15 mm).
4. Resize selected structural members, retaining window reinforcement and stringer sections.
5. Compare regional stresses with analytical predictions and reconcile element-level mass accounting.

## Limitations

The yield assessment is provisional due to restraint-sensitive local stress and static solver warnings. Glazing stress exceeds a generic service-stress reference. The preliminary rigid-ground impact study has unresolved energy and momentum discrepancies; its crash response is not validated. No aircraft certification or experimental validation is claimed. The modal results reflect modeled structural mass, without added passenger inertia.

## Repository contents

- `index.html`: responsive static project page.
- `assets/Regional Aircraft Fuselage - Structural Mass Optimization - Ryan Bonilla.pdf`: complete supplied technical report (82 pages).
- `assets/*.webp`: figures extracted from the report.
- `reported-results.csv`: selected values transcribed from the report with page references.

The original Abaqus CAE/INP/ODB files and Python scripts were not supplied with this package. This is a documented project showcase, not a runnable reproduction of the simulation. AI-assisted scripting and report editing are disclosed in Appendix B of the report.

## Documentation

[Complete technical report](assets/Regional%20Aircraft%20Fuselage%20-%20Structural%20Mass%20Optimization%20-%20Ryan%20Bonilla.pdf) · [Selected numerical results](reported-results.csv)
