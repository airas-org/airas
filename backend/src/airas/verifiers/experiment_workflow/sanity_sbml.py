"""試運転の合成データ（SBML のモデル）。本番のデータを使わずに、同じ形の表を作る。

モデルは、種 A、B、C と、反応 A→B、B→C（質量作用）。行ごとに、反応の速さを変える。
行ごとに、反応に出ない種を足せる（extra_species_counts。長い入力の行を作るため）。
列は、SciGym のデータセット（folder_name、truth_xml、partial、truth_sedml）と同じ。partial は、正解のモデルから反応を除いたもの。
"""


def _sbml(
    model_id: str, rates: list[float], reactions: bool, extra_species_count: int
) -> str:
    species = "".join(
        f'<species id="{name}" compartment="cell" initialConcentration="{amount}" hasOnlySubstanceUnits="false" '
        'boundaryCondition="false" constant="false"/>'
        for name, amount in [("A", 1.0), ("B", 0.0), ("C", 0.0)]
        + [(f"X{n}", 0.0) for n in range(extra_species_count)]
    )
    parameters = "".join(
        f'<parameter id="k{n}" value="{rate}" constant="true"/>'
        for n, rate in enumerate(rates)
    )
    listed = "".join(
        f'<reaction id="r{n}" reversible="false" fast="false"><listOfReactants><speciesReference species="{source}" stoichiometry="1" '
        f'constant="true"/></listOfReactants><listOfProducts><speciesReference species="{target}" stoichiometry="1" constant="true"/>'
        f'</listOfProducts><kineticLaw><math xmlns="http://www.w3.org/1998/Math/MathML"><apply><times/><ci>k{n}</ci><ci>{source}</ci>'
        "</apply></math></kineticLaw></reaction>"
        for n, (source, target) in enumerate((("A", "B"), ("B", "C")))
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core" level="3" version="1">\n'
        f'<model id="{model_id}">\n<listOfCompartments><compartment id="cell" size="1" constant="true"/></listOfCompartments>\n'
        f"<listOfSpecies>{species}</listOfSpecies>\n<listOfParameters>{parameters}</listOfParameters>\n"
        + (f"<listOfReactions>\n{listed}\n</listOfReactions>\n" if reactions else "")
        + "</model>\n</sbml>\n"
    )


def _sedml(model_id: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<sedML xmlns="http://sed-ml.org/sed-ml/level1/version3" level="1" version="3">\n'
        f'<listOfModels><model id="{model_id}" language="urn:sedml:language:sbml" source="truth.xml"/></listOfModels>\n'
        '<listOfSimulations><uniformTimeCourse id="simulation" initialTime="0" outputStartTime="0" outputEndTime="10" numberOfPoints="100">'
        '<algorithm kisaoID="KISAO:0000019"/></uniformTimeCourse></listOfSimulations>\n</sedML>\n'
    )


def rows(extra_species_counts: list[int]) -> list[dict]:
    return [
        {
            "folder_name": f"SANITY{n:04d}",
            "truth_xml": _sbml(f"sanity{n}", [0.5 + n / 10, 0.2], True, extra),
            "partial": _sbml(f"sanity{n}", [0.5 + n / 10, 0.2], False, extra),
            "truth_sedml": _sedml(f"sanity{n}"),
        }
        for n, extra in enumerate(extra_species_counts)
    ]
