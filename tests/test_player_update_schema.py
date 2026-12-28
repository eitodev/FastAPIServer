import unittest

from pydantic import ValidationError

from app.schemas import PlayerUpdate


class PlayerUpdateSchemaTests(unittest.TestCase):
    def test_email_can_be_updated_or_cleared(self):
        self.assertEqual(
            PlayerUpdate(email="player@example.com").model_dump(exclude_unset=True),
            {"email": "player@example.com"},
        )
        self.assertEqual(PlayerUpdate(email=None).model_dump(exclude_unset=True), {"email": None})
        self.assertEqual(PlayerUpdate().model_dump(exclude_unset=True), {})

    def test_invalid_email_and_game_owned_fields_are_rejected(self):
        for payload in ({"email": "invalid"}, {"nickname": "new"}, {"level": 2}, {"player_code": "new"}):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                PlayerUpdate.model_validate(payload)
