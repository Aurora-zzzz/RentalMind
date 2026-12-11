"""Load only the packaged, allowlisted skill documents."""

from pathlib import Path

from ..tools.spec import ToolSpec

SKILL_IDS = ("contract-and-dispute", "listing-risk-vetting", "viewing-checklist")


class SkillLoader:
    def __init__(self, root=None):
        self.root = Path(root) if root else Path(__file__).resolve().parents[3] / "data" / "skills"

    def load(self, skill_id):
        if skill_id not in SKILL_IDS:
            raise ValueError("Unknown skill ID")
        return (self.root / f"{skill_id}.md").read_text(encoding="utf-8")

    def catalog_summary(self):
        lines = []
        for name in SKILL_IDS:
            front = self.load(name).split("---", 2)[1]
            description = next(line.removeprefix("description: ").strip()
                               for line in front.splitlines() if line.startswith("description: "))
            lines.append(f"- {name}: {description}")
        return "\n".join(lines)

    def tool(self):
        return ToolSpec(name="load_skill", description="Load a packaged operating guide on demand.",
                        input_schema={"type": "object", "required": ["skill_id"], "additionalProperties": False,
                                      "properties": {"skill_id": {"type": "string", "enum": list(SKILL_IDS)}}},
                        handler=lambda args, _: {"skill_id": args["skill_id"], "content": self.load(args["skill_id"])},
                        side_effect="none")
