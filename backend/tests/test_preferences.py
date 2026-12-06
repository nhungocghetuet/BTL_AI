import json
import unittest

import httpx
from fastapi.testclient import TestClient

from app.api.preferences import get_llm_client
from app.main import app
from app.services.ai.llm_client import (
    LLMClient,
    LLMConfigurationError,
    LLMRequestError,
)


class FakeLLMClient:
    def __init__(self, response: dict) -> None:
        self.response = response
        self.system_prompt = ""
        self.user_prompt = ""

    async def complete_json(
        self, *, system_prompt: str, user_prompt: str
    ) -> dict:
        self.system_prompt = system_prompt
        self.user_prompt = user_prompt
        return self.response


class PreferenceAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        self.fake_llm = FakeLLMClient(
            {
                "status": "ok",
                "constraints": {
                    "hard_days_off": ["TUESDAY"],
                    "hard_time_rules": [],
                    "soft_days_off": [],
                    "avoid_times": [],
                    "per_course": [],
                    "weights": {"compact_days": 2, "avoid_gaps": 3},
                },
                "issues": [],
            }
        )
        app.dependency_overrides[get_llm_client] = lambda: self.fake_llm

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.client.close()

    def set_response_constraints(self, constraints: dict) -> None:
        self.fake_llm.response = {
            "status": "ok",
            "constraints": constraints,
            "issues": [],
        }

    def test_parse_preferences_returns_validated_constraints(self) -> None:
        response = self.client.post(
            "/api/parse-preferences",
            json={"text": "Nghỉ thứ 3"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["constraints"]["hard_days_off"], ["TUESDAY"]
        )
        self.assertIn("Nghỉ thứ 3", self.fake_llm.user_prompt)

    def test_prompt_supplies_literal_vietnamese_weekday_mapping(self) -> None:
        response = self.client.post(
            "/api/parse-preferences",
            json={"text": "Không học thứ 2"},
        )

        self.assertEqual(response.status_code, 200)
        prompt = json.loads(self.fake_llm.user_prompt)
        self.assertEqual(prompt["weekday_mapping"]["thứ 2"], "MONDAY")
        self.assertEqual(prompt["weekday_mapping"]["thứ 3"], "TUESDAY")
        self.assertIn(
            '"Không học thứ 2" -> hard_days_off=["MONDAY"]',
            self.fake_llm.system_prompt,
        )

    def test_explicit_day_off_uses_day_named_in_request_not_shifted_llm_day(self) -> None:
        self.set_response_constraints(
            {"hard_days_off": ["TUESDAY", "SATURDAY"]}
        )
        response = self.client.post(
            "/api/parse-preferences",
            json={"text": "Không học thứ 2 và thứ 7"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["constraints"]["hard_days_off"],
            ["MONDAY", "SATURDAY"],
        )

    def test_course_time_rule_uses_day_from_its_own_clause(self) -> None:
        self.set_response_constraints(
            {
                "per_course": [
                    {
                        "course_id": "CS101",
                        "mode": "prefer",
                        "strength": "hard",
                        "target": {
                            "days": ["WEDNESDAY"],
                            "time_range": {
                                "unit": "ca",
                                "start": 2,
                                "end": 2,
                            },
                        },
                    }
                ]
            }
        )
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Môn Cơ sở dữ liệu học vào ca 2 thứ 3",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Cơ sở dữ liệu",
                        "time_unit": "ca",
                    }
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["constraints"]["per_course"][0]["target"]["days"],
            ["TUESDAY"],
        )

    def test_hard_period_prohibition_uses_hard_time_rule(self) -> None:
        self.fake_llm.response["constraints"]["hard_time_rules"] = [
            {
                "mode": "avoid",
                "target": {
                    "days": [],
                    "time_range": {
                        "unit": "period",
                        "start": 1,
                        "end": 1,
                    },
                },
            }
        ]
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Không học tiết 1",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Lập trình",
                        "time_unit": "period",
                    }
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            body["constraints"]["hard_time_rules"][0]["mode"], "avoid"
        )
        self.assertEqual(body["constraints"]["avoid_times"], [])

    def test_text_day_off_and_time_avoidance_rules(self) -> None:
        cases = [
            (
                "Nghỉ thứ 7",
                None,
                {"hard_days_off": ["SATURDAY"]},
                "hard_days_off",
                ["SATURDAY"],
            ),
            (
                "Nếu được thì nghỉ thứ 2",
                None,
                {"soft_days_off": [{"day": "MONDAY", "weight": 3}]},
                "soft_days_off",
                [{"day": "MONDAY", "weight": 3}],
            ),
            (
                "Tránh tiết 1",
                "period",
                {
                    "avoid_times": [
                        {
                            "target": {
                                "days": [],
                                "time_range": {
                                    "unit": "period",
                                    "start": 1,
                                    "end": 1,
                                },
                            },
                            "weight": 3,
                        }
                    ]
                },
                "avoid_times",
                [
                    {
                        "target": {
                            "days": [],
                            "time_range": {
                                "unit": "period",
                                "start": 1,
                                "end": 1,
                            },
                        },
                        "weight": 3,
                    }
                ],
            ),
            (
                "Không học tiết 16 17",
                "period",
                {
                    "hard_time_rules": [
                        {
                            "mode": "avoid",
                            "target": {
                                "days": [],
                                "time_range": {
                                    "unit": "period",
                                    "start": 16,
                                    "end": 17,
                                },
                            },
                        }
                    ]
                },
                "hard_time_rules",
                [
                    {
                        "mode": "avoid",
                        "target": {
                            "days": [],
                            "time_range": {
                                "unit": "period",
                                "start": 16,
                                "end": 17,
                            },
                        },
                    }
                ],
            ),
            (
                "Tránh ca 1",
                "ca",
                {
                    "avoid_times": [
                        {
                            "target": {
                                "days": [],
                                "time_range": {
                                    "unit": "ca",
                                    "start": 1,
                                    "end": 1,
                                },
                            },
                            "weight": 3,
                        }
                    ]
                },
                "avoid_times",
                [
                    {
                        "target": {
                            "days": [],
                            "time_range": {
                                "unit": "ca",
                                "start": 1,
                                "end": 1,
                            },
                        },
                        "weight": 3,
                    }
                ],
            ),
        ]

        for text, unit, constraints, field, expected in cases:
            with self.subTest(text=text):
                self.set_response_constraints(constraints)
                selected_courses = []
                if unit is not None:
                    selected_courses = [
                        {
                            "course_id": "CS101",
                            "course_name": "Lập trình",
                            "time_unit": unit,
                        }
                    ]
                response = self.client.post(
                    "/api/parse-preferences",
                    json={"text": text, "selected_courses": selected_courses},
                )

                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(body["status"], "ok")
                self.assertEqual(body["constraints"][field], expected)
                self.assertEqual(body["issues"], [])
                self.assertIn(text, self.fake_llm.system_prompt)

    def test_time_rule_with_mismatched_unit_is_removed_and_reported(self) -> None:
        self.set_response_constraints(
            {
                "avoid_times": [
                    {
                        "target": {
                            "days": [],
                            "time_range": {
                                "unit": "ca",
                                "start": 1,
                                "end": 1,
                            },
                        },
                        "weight": 3,
                    }
                ]
            }
        )
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Tránh ca 1",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Lập trình",
                        "time_unit": "period",
                    }
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "needs_clarification")
        self.assertEqual(body["constraints"]["avoid_times"], [])
        self.assertIn("UNIT_MISMATCH", {issue["code"] for issue in body["issues"]})

    def test_course_rule_is_kept_for_multiple_weekly_meetings(self) -> None:
        self.fake_llm.response["constraints"]["per_course"] = [
            {
                "course_id": "CS101",
                "mode": "prefer",
                "strength": "hard",
                "target": {
                    "days": ["WEDNESDAY"],
                    "time_range": {
                        "unit": "period",
                        "start": 2,
                        "end": 2,
                    },
                },
            }
        ]
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Môn lập trình học tiết 2 thứ tư",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Lập trình",
                        "weekly_meeting_count": 2,
                        "time_unit": "period",
                    }
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(
            body["constraints"]["per_course"][0]["course_id"], "CS101"
        )
        self.assertEqual(body["issues"], [])
        

    def test_course_rule_is_kept_for_single_weekly_meeting(self) -> None:
        self.fake_llm.response["constraints"]["per_course"] = [
            {
                "course_id": "CS101",
                "mode": "prefer",
                "strength": "hard",
                "target": {
                    "days": ["WEDNESDAY"],
                    "time_range": {
                        "unit": "period",
                        "start": 2,
                        "end": 2,
                    },
                },
            }
        ]
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Môn lập trình học tiết 2 thứ tư",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Lập trình",
                        "weekly_meeting_count": 1,
                        "time_unit": "period",
                    }
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(
            body["constraints"]["per_course"][0]["course_id"], "CS101"
        )

    def test_new_rules_validate_and_include_optional_section_metadata(self) -> None:
        self.set_response_constraints(
            {
                "lecturer_rules": [
                    {
                        "course_id": "CS101",
                        "lecturer": "Nguyen Van Nam",
                        "mode": "avoid",
                        "strength": "hard",
                    }
                ],
                "pin_sections": [
                    {"course_id": "CS101", "section_id": "CS101.2"}
                ],
            }
        )
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Tránh thầy Nam và giữ nguyên lớp CS101.2",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Giải tích",
                        "sections": [
                            {
                                "section_id": "CS101.2",
                                "lecturer": "Nguyễn Văn Nam",
                            },
                            {
                                "section_id": "CS101.3",
                                "lecturer": "Trần Minh",
                            },
                        ],
                    }
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(
            body["constraints"]["lecturer_rules"][0]["course_id"], "CS101"
        )
        self.assertEqual(
            body["constraints"]["pin_sections"][0]["section_id"], "CS101.2"
        )
        prompt = json.loads(self.fake_llm.user_prompt)
        self.assertEqual(
            prompt["selected_courses"][0]["section_ids"],
            ["CS101.2"],
        )
        self.assertEqual(
            prompt["selected_courses"][0]["lecturers"],
            ["Nguyễn Văn Nam"],
        )
        self.assertNotIn("confirmed_days", self.fake_llm.user_prompt)
        self.assertNotIn("schedule_complete", self.fake_llm.user_prompt)

    def test_soft_new_rules_and_daily_unit_are_preserved(self) -> None:
        self.set_response_constraints(
            {
                "lecturer_rules": [
                    {
                        "course_id": "*",
                        "lecturer": "Nguyen Van Nam",
                        "mode": "prefer",
                        "strength": "soft",
                        "weight": 4,
                    }
                ],
                "days_count": {
                    "min_days": 3,
                    "max_days": 3,
                    "strength": "soft",
                    "weight": 2,
                },
                "daily_load": {
                    "unit": "period",
                    "min_per_day": 3,
                    "strength": "soft",
                    "weight": 3,
                },
                "day_relations": [
                    {
                        "courses": ["CS101", "MATH201"],
                        "relation": "same_day",
                        "strength": "soft",
                        "weight": 5,
                    }
                ],
            }
        )
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Nếu được học thầy Nam ở mọi môn, học đúng 3 ngày và ít nhất 3 tiết mỗi ngày",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Giải tích",
                        "time_unit": "period",
                        "sections": [
                            {
                                "section_id": "CS101.1",
                                "lecturer": "Nguyễn Văn Nam",
                            }
                        ],
                    },
                    {
                        "course_id": "MATH201",
                        "course_name": "Đại số",
                        "time_unit": "period",
                        "sections": [
                            {
                                "section_id": "MATH201.1",
                                "lecturer": "Trần Minh",
                            }
                        ],
                    },
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(
            body["constraints"]["lecturer_rules"][0]["course_id"], "*"
        )
        self.assertEqual(body["constraints"]["lecturer_rules"][0]["weight"], 4)
        self.assertEqual(body["constraints"]["days_count"]["min_days"], 3)
        self.assertEqual(body["constraints"]["days_count"]["max_days"], 3)
        self.assertEqual(body["constraints"]["daily_load"]["unit"], "period")
        self.assertEqual(body["constraints"]["day_relations"][0]["relation"], "same_day")

    def test_invalid_new_rules_are_removed_and_reported(self) -> None:
        self.set_response_constraints(
            {
                "lecturer_rules": [
                    {
                        "course_id": "MISSING",
                        "lecturer": "Dr. Nam",
                        "mode": "prefer",
                        "strength": "hard",
                    },
                    {
                        "course_id": "CS101",
                        "lecturer": "Dr. Unknown",
                        "mode": "avoid",
                        "strength": "hard",
                    },
                    {
                        "course_id": "CS101",
                        "lecturer": "Nguyen Van Nam",
                        "mode": "prefer",
                        "strength": "hard",
                    },
                ],
                "days_count": {
                    "min_days": 4,
                    "max_days": 2,
                    "strength": "hard",
                },
                "pin_sections": [
                    {"course_id": "CS101", "section_id": "WRONG-COURSE-CLASS"}
                ],
                "day_relations": [
                    {
                        "courses": ["CS101", "CS101"],
                        "relation": "same_day",
                        "strength": "hard",
                    },
                    {
                        "courses": ["CS101", "MISSING"],
                        "relation": "different_day",
                        "strength": "hard",
                    },
                    {
                        "courses": ["CS101", "MATH201"],
                        "relation": "same_day",
                        "strength": "hard",
                    },
                ],
            }
        )
        response = self.client.post(
            "/api/parse-preferences",
            json={
                "text": "Ưu tiên thầy Nam, học ít ngày và các môn học chung ngày",
                "selected_courses": [
                    {
                        "course_id": "CS101",
                        "course_name": "Giải tích",
                        "sections": [
                            {
                                "section_id": "CS101.1",
                                "lecturer": "Nguyễn Văn Nam",
                            },
                            {
                                "section_id": "CS101.2",
                                "lecturer": "Nguyen Van Nam",
                            },
                        ],
                    },
                    {
                        "course_id": "MATH201",
                        "course_name": "Đại số",
                    },
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "needs_clarification")
        self.assertEqual(
            [rule["lecturer"] for rule in body["constraints"]["lecturer_rules"]],
            ["Nguyen Van Nam"],
        )
        self.assertIsNone(body["constraints"]["days_count"])
        self.assertEqual(body["constraints"]["pin_sections"], [])
        self.assertEqual(
            [rule["courses"] for rule in body["constraints"]["day_relations"]],
            [["CS101", "MATH201"]],
        )
        codes = {issue["code"] for issue in body["issues"]}
        self.assertTrue(
            {
                "UNKNOWN_COURSE",
                "UNKNOWN_LECTURER",
                "AMBIGUOUS",
                "OUT_OF_RANGE",
                "UNKNOWN_SECTION",
            }.issubset(codes)
        )

    def test_blank_text_is_rejected(self) -> None:
        response = self.client.post(
            "/api/parse-preferences",
            json={"text": "   "},
        )

        self.assertEqual(response.status_code, 422)

    def test_missing_llm_key_returns_service_unavailable(self) -> None:
        app.dependency_overrides[get_llm_client] = lambda: LLMClient(api_key="")
        response = self.client.post(
            "/api/parse-preferences",
            json={"text": "Nghỉ thứ 3"},
        )

        self.assertEqual(response.status_code, 503)


class LLMClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_json_uses_openai_compatible_chat_api(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer test-key")
            self.assertEqual(
                json.loads(request.content)["response_format"]["type"],
                "json_object",
            )
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"ok": true}'}}]},
            )

        client = LLMClient(
            api_key="test-key",
            base_url="https://llm.example/v1",
            transport=httpx.MockTransport(handler),
        )

        result = await client.complete_json(
            system_prompt="system",
            user_prompt="user",
        )

        self.assertEqual(result, {"ok": True})

    async def test_missing_key_and_invalid_provider_status_are_explicit(self) -> None:
        missing_key_client = LLMClient(api_key="")
        with self.assertRaises(LLMConfigurationError):
            await missing_key_client.complete_json(
                system_prompt="system",
                user_prompt="user",
            )

        async def error_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429)

        rate_limited_client = LLMClient(
            api_key="test-key",
            transport=httpx.MockTransport(error_handler),
        )
        with self.assertRaises(LLMRequestError):
            await rate_limited_client.complete_json(
                system_prompt="system",
                user_prompt="user",
            )


if __name__ == "__main__":
    unittest.main()
