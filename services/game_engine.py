"""
Vampir-Köylü (Werewolf/Mafia) Game Engine — Pure Turkish.
Handles game sessions, role assignments, night actions, day voting, win conditions,
and database persistence.
"""

import asyncio
import inspect
import json
import logging
import random
from typing import Any, Dict, List, Optional

from services.ai_service import ai_service

try:
    from database import models
except ImportError:
    models = None

logger = logging.getLogger(__name__)


class GameRole:
    VAMPIR = "VAMPİR"
    KENDLI = "KÖYLÜ"
    DOKTOR = "DOKTOR"
    KAHIN = "KÂHİN"


class GamePhase:
    LOBBY = "LOBBY"
    NIGHT = "NIGHT"
    DAY = "DAY"
    VOTING = "VOTING"
    FINISHED = "FINISHED"


ROLE_DESCRIPTIONS = {
    GameRole.VAMPIR: "🧛 <b>VAMPİR</b>: Geceleri diğer vampirlerle birleşerek köylüleri avlıyorsunuz. Amacınız köyü ele geçirmektir!",
    GameRole.KENDLI: "👨‍🌾 <b>KÖYLÜ</b>: Masum bir köy sakinisiniz. Gündüz tartışmalarında ve oylamalarda vampirleri bulmalısınız!",
    GameRole.DOKTOR: "🩺 <b>DOKTOR</b>: Köyün doktoru. Her gece birini seçerek vampir saldırısından koruyabilirsiniz (kendinizi de seçebilirsiniz).",
    GameRole.KAHIN: "🔮 <b>KÂHİN</b>: Gizli gerçekleri gören bilge. Her gece birini seçip onun vampir olup olmadığını öğrenebilirsiniz.",
}


class GameEngine:
    """Core game engine for Vampir-Köylü."""

    def __init__(self, ai_svc=None):
        self.ai = ai_svc or ai_service
        self.games: Dict[str, dict] = {}
        self.chat_games: Dict[int, str] = {}

    async def _safe_db_call(self, func_name: str, *args, **kwargs):
        """Safely invoke functions from database.models if available."""
        if not models:
            return None
        func = getattr(models, func_name, None)
        if not func:
            return None

        try:
            res = func(*args, **kwargs)
            if inspect.iscoroutine(res):
                return await res
            return res
        except Exception as e:
            logger.warning(f"Database call models.{func_name} failed: {e}")
            return None

    async def create_game(self, chat_id: int, creator_id: Optional[int] = None, creator_name: Optional[str] = None) -> dict:
        """Create a new game session in LOBBY phase."""
        game_id = f"game_{chat_id}"

        game_state = {
            "game_id": game_id,
            "chat_id": chat_id,
            "creator_id": creator_id,
            "phase": GamePhase.LOBBY,
            "round": 0,
            "players": {},
            "night_actions": {
                "vampir_targets": {},
                "doktor_target": None,
                "kahin_target": None,
            },
            "votes": {},
            "winner": None,
            "narrative": "Oyun lobisi oluşturuldu. Katılımcıların katılması bekleniyor.",
        }

        if creator_id:
            game_state["players"][creator_id] = {
                "user_id": creator_id,
                "username": creator_name or f"Oyuncu_{creator_id}",
                "role": None,
                "is_alive": True,
            }

        self.games[game_id] = game_state
        self.chat_games[chat_id] = game_id

        await self._safe_db_call("create_game", chat_id)
        await self._safe_db_call("update_game", game_id, game_state)

        return game_state

    async def add_player(self, game_id: str, user_id: int, username: str) -> bool:
        """Add a player to the lobby."""
        game = self.games.get(game_id)
        if not game:
            game = await self.get_game_state(game_id)

        if not game or game["phase"] != GamePhase.LOBBY:
            return False

        if user_id in game["players"]:
            return False

        game["players"][user_id] = {
            "user_id": user_id,
            "username": username or f"Oyuncu_{user_id}",
            "role": None,
            "is_alive": True,
        }

        await self._safe_db_call("update_game", game_id, game)
        return True

    def calculate_roles(self, player_count: int) -> List[str]:
        """
        Distribute roles based on player count:
        - 4-5 players: 1 vampir, 1 doktor, 1 kahin, rest köylü
        - 6-8 players: 2 vampir, 1 doktor, 1 kahin, rest köylü
        - 9+ players: 3 vampir, 1 doktor, 1 kahin, rest köylü
        """
        if player_count < 4:
            raise ValueError("Oyun için en az 4 oyuncu gereklidir.")

        if player_count in (4, 5):
            vampir_count = 1
        elif 6 <= player_count <= 8:
            vampir_count = 2
        else:
            vampir_count = 3

        doktor_count = 1
        kahin_count = 1
        kendli_count = player_count - (vampir_count + doktor_count + kahin_count)

        roles = (
            [GameRole.VAMPIR] * vampir_count
            + [GameRole.DOKTOR] * doktor_count
            + [GameRole.KAHIN] * kahin_count
            + [GameRole.KENDLI] * kendli_count
        )
        random.shuffle(roles)
        return roles

    async def start_game(self, game_id: str) -> dict:
        """Assign roles, switch to NIGHT, generate start narrative."""
        game = self.games.get(game_id)
        if not game:
            game = await self.get_game_state(game_id)

        if not game:
            raise ValueError("Oyun bulunamadı.")

        player_ids = list(game["players"].keys())
        if len(player_ids) < 4:
            raise ValueError(f"Oyunu başlatmak için en az 4 oyuncu gereklidir! (Şu an: {len(player_ids)})")

        roles = self.calculate_roles(len(player_ids))
        role_assignments = {}

        for user_id, role in zip(player_ids, roles):
            game["players"][user_id]["role"] = role
            game["players"][user_id]["is_alive"] = True
            role_assignments[user_id] = role

        game["phase"] = GamePhase.NIGHT
        game["round"] = 1
        game["night_actions"] = {
            "vampir_targets": {},
            "doktor_target": None,
            "kahin_target": None,
        }
        game["votes"] = {}

        try:
            narrative = await self.ai.generate_game_narrative({
                "phase": "NIGHT_START",
                "round": 1,
            })
            game["narrative"] = narrative
        except Exception as e:
            logger.warning(f"Failed to generate start narrative: {e}")
            game["narrative"] = "🌙 Köyün üzerine zifiri karanlık çöktü... Vampirler av peşinde!"

        await self._safe_db_call("update_game", game_id, game)
        return role_assignments

    async def process_night_action(
        self, game_id: str, user_id: int, action: str, target_id: int
    ) -> dict:
        """Process night actions."""
        game = self.games.get(game_id)
        if not game:
            game = await self.get_game_state(game_id)

        if not game or game["phase"] != GamePhase.NIGHT:
            return {"status": "error", "message": "Şu an gece aşaması değil veya oyun bulunamadı."}

        player = game["players"].get(user_id)
        if not player or not player["is_alive"]:
            return {"status": "error", "message": "Bu oyunda yer almıyorsunuz veya elendiniz."}

        target = game["players"].get(target_id)
        if not target or not target["is_alive"]:
            return {"status": "error", "message": "Seçilen hedef oyunda değil veya artık hayatta değil."}

        role = player["role"]
        actions = game["night_actions"]
        seer_result = None

        if role == GameRole.VAMPIR or action == "kill":
            actions["vampir_targets"][user_id] = target_id
            msg = f"Kurban olarak {target['username']} seçildi."
        elif role == GameRole.DOKTOR or action == "save":
            actions["doktor_target"] = target_id
            msg = f"Korumak için {target['username']} seçildi."
        elif role == GameRole.KAHIN or action == "reveal":
            actions["kahin_target"] = target_id
            target_role = target["role"]
            is_vampir = target_role == GameRole.VAMPIR
            seer_result = {
                "target_id": target_id,
                "target_name": target["username"],
                "role": target_role,
                "is_vampir": is_vampir,
                "message": (
                    f"🔮 {target['username']} kişisinin gerçek kimliği: "
                    f"{'🧛 VAMPİR!' if is_vampir else '👨‍🌾 Köylü tarafı (Vampir değil)'}"
                ),
            }
            msg = seer_result["message"]
        else:
            return {"status": "error", "message": "Gece hamlesi yapma yetkiniz yok."}

        alive_players = self.get_alive_players(game_id)
        alive_vampirs = [p for p in alive_players if p["role"] == GameRole.VAMPIR]
        alive_doktor = any(p["role"] == GameRole.DOKTOR for p in alive_players)
        alive_kahin = any(p["role"] == GameRole.KAHIN for p in alive_players)

        vampir_done = len(actions["vampir_targets"]) >= len(alive_vampirs)
        doktor_done = (not alive_doktor) or (actions["doktor_target"] is not None)
        kahin_done = (not alive_kahin) or (actions["kahin_target"] is not None)

        all_actions_complete = vampir_done and doktor_done and kahin_done

        await self._safe_db_call("update_game", game_id, game)

        return {
            "status": "success",
            "message": msg,
            "action": action or role,
            "seer_result": seer_result,
            "all_actions_complete": all_actions_complete,
        }

    async def resolve_night(self, game_id: str) -> dict:
        """Finalize the night phase."""
        game = self.games.get(game_id)
        if not game:
            game = await self.get_game_state(game_id)

        if not game:
            raise ValueError("Oyun bulunamadı.")

        actions = game["night_actions"]
        vampir_targets = list(actions["vampir_targets"].values())
        doktor_target = actions["doktor_target"]

        victim_id = None
        if vampir_targets:
            victim_id = max(set(vampir_targets), key=vampir_targets.count)

        saved = False
        died_player = None

        if victim_id is not None:
            if victim_id == doktor_target:
                saved = True
            else:
                died_player = game["players"].get(victim_id)
                if died_player:
                    died_player["is_alive"] = False

        game["phase"] = GamePhase.DAY
        game["votes"] = {}

        win_result = self.check_win_condition(game_id)
        if win_result:
            game["phase"] = GamePhase.FINISHED
            game["winner"] = win_result["winner"]

        victim_name = died_player["username"] if died_player else (
            game["players"][victim_id]["username"] if victim_id and saved else None
        )
        try:
            narrative = await self.ai.generate_game_narrative({
                "phase": "NIGHT_RESULT",
                "victim": victim_name,
                "saved": saved,
                "round": game["round"],
            })
            game["narrative"] = narrative
        except Exception as e:
            logger.warning(f"Narrative error: {e}")
            if saved:
                game["narrative"] = f"☀️ Sabah oldu! Doktor {victim_name} kişisini kurtardı, kan dökülmedi!"
            elif died_player:
                game["narrative"] = f"☀️ Sabah oldu. Vampirler {victim_name} kişisini katletti..."
            else:
                game["narrative"] = "☀️ Sabah oldu. Gece sakin geçti, kimse ölmedi."

        await self._safe_db_call("update_game", game_id, game)

        return {
            "saved": saved,
            "victim_name": victim_name,
            "died_player": died_player,
            "narrative": game["narrative"],
            "win_result": win_result,
        }

    async def process_vote(self, game_id: str, user_id: int, target_id: int) -> dict:
        """Record a day vote."""
        game = self.games.get(game_id)
        if not game:
            game = await self.get_game_state(game_id)

        if not game or game["phase"] not in (GamePhase.DAY, GamePhase.VOTING):
            return {"status": "error", "message": "Şu an oylama zamanı değil."}

        game["phase"] = GamePhase.VOTING

        voter = game["players"].get(user_id)
        if not voter or not voter["is_alive"]:
            return {"status": "error", "message": "Yalnızca hayatta olan oyuncular oy kullanabilir."}

        target = game["players"].get(target_id)
        if not target or not target["is_alive"]:
            return {"status": "error", "message": "Yalnızca hayattaki bir oyuncuya oy verebilirsiniz."}

        game["votes"][user_id] = target_id
        alive_players = self.get_alive_players(game_id)
        all_voted = len(game["votes"]) >= len(alive_players)

        await self._safe_db_call("update_game", game_id, game)

        return {
            "status": "success",
            "message": f"Oyunuz {target['username']} için kaydedildi.",
            "votes_count": len(game["votes"]),
            "total_alive": len(alive_players),
            "all_voted": all_voted,
        }

    async def resolve_voting(self, game_id: str) -> dict:
        """Tally day votes and eliminate top voted player."""
        game = self.games.get(game_id)
        if not game:
            game = await self.get_game_state(game_id)

        if not game:
            raise ValueError("Oyun bulunamadı.")

        votes = game["votes"]
        if not votes:
            eliminated = None
        else:
            vote_counts: Dict[int, int] = {}
            for target_id in votes.values():
                vote_counts[target_id] = vote_counts.get(target_id, 0) + 1

            max_votes = max(vote_counts.values())
            top_candidates = [tid for tid, count in vote_counts.items() if count == max_votes]

            if len(top_candidates) == 1:
                eliminated_id = top_candidates[0]
                eliminated = game["players"].get(eliminated_id)
                if eliminated:
                    eliminated["is_alive"] = False
            else:
                eliminated = None

        win_result = self.check_win_condition(game_id)

        if win_result:
            game["phase"] = GamePhase.FINISHED
            game["winner"] = win_result["winner"]
            await self._safe_db_call("end_game", game_id)
        else:
            game["phase"] = GamePhase.NIGHT
            game["round"] += 1
            game["night_actions"] = {
                "vampir_targets": {},
                "doktor_target": None,
                "kahin_target": None,
            }
            game["votes"] = {}

        eliminated_name = eliminated["username"] if eliminated else None
        eliminated_role = eliminated["role"] if eliminated else ""
        try:
            narrative = await self.ai.generate_game_narrative({
                "phase": "VOTING_RESULT",
                "eliminated": eliminated_name,
                "role": eliminated_role,
                "round": game["round"],
            })
            game["narrative"] = narrative
        except Exception as e:
            logger.warning(f"Narrative error: {e}")
            if eliminated:
                game["narrative"] = f"⚖️ Köy halkı {eliminated_name} kişisini astı! Rolü: {eliminated_role}."
            else:
                game["narrative"] = "⚖️ Oylar eşit çıktı. Bugün kimse idam edilmedi."

        await self._safe_db_call("update_game", game_id, game)

        return {
            "eliminated": eliminated,
            "narrative": game["narrative"],
            "win_result": win_result,
            "next_phase": game["phase"],
        }

    def check_win_condition(self, game_id: str) -> Optional[dict]:
        """Check win condition."""
        alive = self.get_alive_players(game_id)
        vampirs = [p for p in alive if p.get("role") == GameRole.VAMPIR]
        villagers = [p for p in alive if p.get("role") != GameRole.VAMPIR]

        if not vampirs:
            return {
                "winner": GameRole.KENDLI,
                "reason": "Bütün vampirler yok edildi! Köylüler kazandı!",
            }

        if len(vampirs) >= len(villagers):
            return {
                "winner": GameRole.VAMPIR,
                "reason": "Vampirler köyde çoğunluğu ele geçirdi! Vampirler kazandı!",
            }

        return None

    def get_alive_players(self, game_id: str) -> List[dict]:
        """Return list of players who are alive."""
        game = self.games.get(game_id)
        if not game:
            return []
        return [p for p in game["players"].values() if p.get("is_alive", True)]

    async def get_game_state(self, game_id: str) -> dict:
        """Return current game state."""
        if game_id in self.games:
            return self.games[game_id]

        db_game = await self._safe_db_call("get_active_game", game_id)
        if db_game and isinstance(db_game, dict):
            self.games[game_id] = db_game
            return db_game

        return {}

    def get_game_by_chat(self, chat_id: int) -> Optional[dict]:
        """Get active game state by chat_id."""
        game_id = self.chat_games.get(chat_id) or f"game_{chat_id}"
        return self.games.get(game_id)


# Global game engine instance
game_engine = GameEngine()
