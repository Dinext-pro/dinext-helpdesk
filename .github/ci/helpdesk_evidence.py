"""Reassemble compatibility evidence for each supported HRMS upgrade path."""

import json
from pathlib import Path
import shutil
import sys
from xml.etree import ElementTree as ET


UPGRADES = ("15.59.2", "15.64.5")


def read_report(path):
    root = ET.parse(path).getroot()
    cases = list(root.iter("testcase"))
    if not any(case.find("skipped") is None for case in cases):
        raise ValueError(f"No tests executed in {path}")
    if any(case.find("error") is not None or case.find("failure") is not None for case in cases):
        raise ValueError(f"Unsuccessful tests in {path}")
    return root, cases


def assemble(input_dir, output_dir, revision):
    for version in UPGRADES:
        prefix = input_dir / f"helpdesk-evidence-hrms-{version}"
        main = Path(f"{prefix}-hrms")
        environment = json.loads((main / "environment.json").read_text())
        if environment["helpdesk"] != revision:
            raise ValueError(f"HRMS {version} evidence is from a different revision")
        expected = {key: environment[key] for key in ("input_shas", "helpdesk", "python", "node")}
        combined = ET.Element("testsuites")
        found = set()
        for group in ("tickets", "other", "hrms"):
            part = Path(f"{prefix}-{group}")
            details = json.loads((part / "environment.json").read_text())
            if any(details[key] != value for key, value in expected.items()):
                raise ValueError(f"Upgrade inputs differ in the HRMS {version} {group} group")
            root, cases = read_report(part / "helpdesk.xml")
            for case in cases:
                name = case.get("classname"), case.get("name")
                if name in found:
                    raise ValueError(f"Repeated Helpdesk test {name} for HRMS {version}")
                found.add(name)
            combined.extend((root,) if root.tag == "testsuite" else root.findall("testsuite"))
        output = output_dir / version
        output.mkdir(parents=True)
        ET.ElementTree(combined).write(output / "helpdesk.xml", encoding="utf-8", xml_declaration=True)
        for report in ("leave-application.xml", "leave-ledger.xml"):
            read_report(main / report)
            shutil.copyfile(main / report, output / report)
        shutil.copyfile(main / "environment.json", output / "environment.json")


if __name__ == "__main__":
    inputs, output, revision = sys.argv[1:]
    assemble(Path(inputs), Path(output), revision)
