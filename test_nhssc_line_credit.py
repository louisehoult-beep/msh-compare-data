"""A NHSSC line is credited to the company the line names, not the search term's."""
import sys
sys.path.insert(0, "scripts")
sys.path.insert(0, "company-aliases")
from build_differentiator import line_supplier
from company_alias import load_registry

reg = load_registry()
# another company's line under a shared search term moves to that company
assert line_supplier("GBUK Group", "GENX MEDICARE LTD", reg) == "GenX MediCare Ltd"
assert line_supplier("Storz Medical UK", "KARL STORZ ENDOSCOPY (UK) LTD", reg) == "Karl Storz UK"
# the same company under a catalogue spelling stays
assert line_supplier("Abena UK Limited", "ABENA UK LTD", reg) == "Abena UK Limited"
# an unresolved depot variant stays with the term's supplier
assert line_supplier("Essity UK Limited", "ESSITY UK TENA HM", reg) == "Essity UK Limited"
print("OK")
