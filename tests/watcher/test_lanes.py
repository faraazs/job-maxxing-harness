import unittest

from watcher.lanes import lane_of

AI_TEXT = ("You will help customers build with large language models and generative AI. "
           "Design AI agents on our foundation models; deploy LLMs in production.")


class LanesTest(unittest.TestCase):
    def test_lane_table(self):
        table = {
            "Forward Deployed Engineer": "D",
            "Applied AI Engineer": "D",
            "GTM Engineer": "C",
            "Analytics Engineer": "E",
            "BI Engineer": "E",
            "Technical Product Manager": "F",
            "AI Product Manager": "F",
            "Implementation Engineer": "A",
            "Technical Account Manager": "A",
            "Customer Engineer": "A",
            "Customer Success Engineer": "A",
            "Solutions Engineer": "B",
            "Senior Software Engineer": None,
            "Data Engineer": None,
            "Support Engineer": None,
            "Customer Experience Engineer": None,
            "Onboarding Specialist": None,
            "Wire Harness Technician": None,
            "Software Engineer Intern": None,
            "Harness Engineer, AI Agents": "D",
            "Forward Deployed Banker": None,
            "Forward Deployed Investor": None,
            "Forward Deployed Software Engineer": "D",
            "Forward-Deployed AI Engineer": "D",
            "Deployment Strategist": "D",
        }
        for title, lane in table.items():
            with self.subTest(title=title):
                self.assertEqual(lane_of(title), lane)

    def test_agent_harness_and_fde_titles(self):
        d = ["Harness Engineer", "Senior Harness Engineer", "Member of Technical Staff, Harness", "Agent Harness Engineer",
             "Agent Engineer", "Agents Engineer", "Agentic Systems Engineer", "Senior Agentic Software Engineer", "Agent Developer",
             "Software Engineer, Agents", "Senior Software Engineer - Agents", "Software Engineer (Agents)",
             "Senior Software Engineer, Agentic Apps", "Software Engineer, Agent Platform", "Product Engineer, Agents",
             "Member of Technical Staff, Agents", "Context Engineer", "Software Engineer, Forward Deployed",
             "Forward Deployed Full-Stack Software Engineer", "Forward Deployed Developer", "FDE", "FDE, Enterprise"]
        none = ["Harness Technician", "Wire Harness Engineer", "Test Harness Engineer", "Harness Design Engineer", "Harness Assembler",
                "Technical Recruiter, Forward Deployed Engineering", "Real Estate Agent", "Customer Service Agent",
                "Agent Success Manager", "Insurance Agent", "Support Engineer, Agents", "Software Engineer, Payments"]
        for title, lane in [(t, "D") for t in d] + [(t, None) for t in none]:
            with self.subTest(title=title):
                self.assertEqual(lane_of(title), lane)

    def test_a_bare_harness_title_is_settled_by_the_text(self):
        self.assertEqual(lane_of("Harness Engineer", "Own our agent harness: context engineering, evals and coding agents."), "D")
        self.assertIsNone(lane_of("Harness Engineer", "Route electrical looms in CATIA and release drawings for the vehicle."))

    def test_solutions_architect_ai_text(self):
        self.assertEqual(lane_of("Solutions Architect", AI_TEXT), "D")
        self.assertEqual(lane_of("Solutions Architect", "You will run discovery calls and demos for our CRM."), "B")
        self.assertEqual(lane_of("Solutions Architect"), "B")

    def test_entities_and_case(self):
        self.assertEqual(lane_of("FORWARD DEPLOYED ENGINEER (Remote)"), "D")
        self.assertEqual(lane_of("Sr. Solutions Engineer &amp; Architect"), "B")


if __name__ == "__main__":
    unittest.main()
