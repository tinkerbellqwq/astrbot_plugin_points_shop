"""
积分商城插件 - Mock 测试
测试 database.py 的完整业务逻辑 + 模拟插件交互流程
"""

import os
import sys
import json
import unittest
import tempfile
from pathlib import Path
from datetime import datetime
from unittest.mock import MagicMock, patch

# ==================== Mock AstrBot 依赖 ====================
# 在导入插件模块前，先 mock 掉 astrbot 的依赖

mock_logger = MagicMock()
mock_astrbot_api = MagicMock()
mock_astrbot_api.logger = mock_logger

# mock astrbot.api
sys.modules["astrbot"] = MagicMock()
sys.modules["astrbot.api"] = mock_astrbot_api

# mock astrbot.api.event
mock_event_module = MagicMock()

class MockFilter:
    class EventMessageType:
        GROUP_MESSAGE = "GROUP_MESSAGE"
        PRIVATE_MESSAGE = "PRIVATE_MESSAGE"
        OTHER_MESSAGE = "OTHER_MESSAGE"
        ALL = "ALL"

    class PermissionType:
        ADMIN = "ADMIN"
        MEMBER = "MEMBER"

    @staticmethod
    def command(*args, **kwargs):
        def decorator(func):
            return func
        return decorator

    @staticmethod
    def event_message_type(*args, **kwargs):
        def decorator(func):
            return func
        return decorator

    @staticmethod
    def permission_type(*args, **kwargs):
        def decorator(func):
            return func
        return decorator

    @staticmethod
    def command_group(*args, **kwargs):
        def decorator(func):
            return func
        return decorator

mock_event_module.filter = MockFilter()

class MockAstrMessageEvent:
    """模拟消息事件"""
    def __init__(self, sender_id="user1", group_id="group1", message_str="", message_chain=None, raw_message=None):
        self._sender_id = sender_id
        self.message_obj = MagicMock()
        self.message_obj.group_id = group_id
        self.message_obj.message_str = message_str
        self.message_obj.raw_message = raw_message or {}
        self.message_obj.message = message_chain or []

    def get_sender_id(self):
        return self._sender_id

    def get_sender_name(self):
        return f"User_{self._sender_id}"

    def plain_result(self, text):
        return {"type": "plain", "text": text}

    def chain_result(self, chain):
        return {"type": "chain", "chain": chain}

    def image_result(self, url):
        return {"type": "image", "url": url}

mock_event_module.AstrMessageEvent = MockAstrMessageEvent
sys.modules["astrbot.api.event"] = mock_event_module

# mock astrbot.api.star
mock_star_module = MagicMock()

class MockStar:
    def __init__(self, context=None):
        self.context = context

mock_star_module.Star = MockStar
mock_star_module.Context = MagicMock
sys.modules["astrbot.api.star"] = mock_star_module

# mock astrbot.core.utils.astrbot_path
mock_path_module = MagicMock()
_temp_dir = tempfile.mkdtemp()
mock_path_module.get_astrbot_data_path = lambda: _temp_dir
sys.modules["astrbot.core"] = MagicMock()
sys.modules["astrbot.core.utils"] = MagicMock()
sys.modules["astrbot.core.utils.astrbot_path"] = mock_path_module

# mock astrbot.api.message_components
mock_comp_module = MagicMock()

class MockAt:
    type = "at"
    def __init__(self, qq=""):
        self.qq = str(qq)
    def __repr__(self):
        return f"At(qq={self.qq})"

class MockPlain:
    type = "plain"
    def __init__(self, text=""):
        self.text = text
    def __repr__(self):
        return f"Plain({self.text[:20]}...)"

mock_comp_module.At = MockAt
mock_comp_module.Plain = MockPlain
sys.modules["astrbot.api.message_components"] = mock_comp_module

# ==================== 现在可以安全导入插件模块 ====================
# 将插件目录加入 sys.path
plugin_dir = Path(__file__).parent
sys.path.insert(0, str(plugin_dir.parent))

from database import PointsDB


# ==================== 测试用例 ====================

class TestPointsDB(unittest.TestCase):
    """测试数据库模块"""

    def setUp(self):
        """每个测试前创建临时数据库"""
        self.db_file = tempfile.mktemp(suffix=".db")
        self.db = PointsDB(self.db_file)

    def tearDown(self):
        """清理临时数据库"""
        try:
            os.unlink(self.db_file)
        except:
            pass

    # ---------- 用户操作测试 ----------

    def test_get_or_create_user_new(self):
        """新用户自动创建"""
        user = self.db.get_or_create_user("user1", "group1")
        self.assertEqual(user["user_id"], "user1")
        self.assertEqual(user["group_id"], "group1")
        self.assertEqual(user["points"], 0)
        self.assertEqual(user["total_sign_days"], 0)
        self.assertEqual(user["invite_count"], 0)

    def test_get_or_create_user_existing(self):
        """已存在的用户返回已有数据"""
        self.db.get_or_create_user("user1", "group1")
        self.db.update_user_points("user1", "group1", 100)
        user = self.db.get_or_create_user("user1", "group1")
        self.assertEqual(user["points"], 100)

    def test_multi_group_isolation(self):
        """不同群的积分互相独立"""
        self.db.update_user_points("user1", "group1", 100)
        self.db.update_user_points("user1", "group2", 200)

        u1 = self.db.get_or_create_user("user1", "group1")
        u2 = self.db.get_or_create_user("user1", "group2")
        self.assertEqual(u1["points"], 100)
        self.assertEqual(u2["points"], 200)

    def test_update_user_points(self):
        """积分增减"""
        new_points = self.db.update_user_points("user1", "group1", 50)
        self.assertEqual(new_points, 50)
        new_points = self.db.update_user_points("user1", "group1", 30)
        self.assertEqual(new_points, 80)
        new_points = self.db.update_user_points("user1", "group1", -20)
        self.assertEqual(new_points, 60)

    # ---------- 签到测试 ----------

    def test_sign_in_success(self):
        """签到成功（签到几天得几积分）"""
        result = self.db.update_sign_in("user1", "group1", reward=10)
        self.assertTrue(result["success"])
        self.assertEqual(result["user"]["points"], 1)  # 第1天 = +1
        self.assertEqual(result["user"]["total_sign_days"], 1)
        self.assertEqual(result["reward"], 1)

    def test_sign_in_duplicate(self):
        """重复签到失败"""
        self.db.update_sign_in("user1", "group1", reward=10)
        result = self.db.update_sign_in("user1", "group1", reward=10)
        self.assertFalse(result["success"])
        self.assertEqual(result["user"]["total_sign_days"], 1)  # 天数不变

    def test_sign_in_consecutive_days(self):
        """连续多天签到（累积奖励：第1天+1，第2天+2）"""
        self.db.update_sign_in("user1", "group1", reward=10)
        # 模拟修改 last_sign_date 为昨天
        import sqlite3
        conn = sqlite3.connect(self.db_file)
        from datetime import timedelta
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        conn.execute(
            "UPDATE users SET last_sign_date = ? WHERE user_id = ? AND group_id = ?",
            (yesterday, "user1", "group1")
        )
        conn.commit()
        conn.close()

        result = self.db.update_sign_in("user1", "group1", reward=10)
        self.assertTrue(result["success"])
        self.assertEqual(result["user"]["total_sign_days"], 2)
        self.assertEqual(result["user"]["points"], 3)  # 第1天+1 + 第2天+2 = 3

    # ---------- 邀请测试 ----------

    def test_add_invite_count(self):
        """邀请计数和积分增加"""
        result = self.db.add_invite_count("user1", "group1", reward=50, invited_user_id="new_user")
        self.assertTrue(result["success"])
        self.assertEqual(result["new_points"], 50)
        user = self.db.get_or_create_user("user1", "group1")
        self.assertEqual(user["invite_count"], 1)

    def test_duplicate_invite(self):
        """同一个人重复邀请不发放奖励"""
        r1 = self.db.add_invite_count("inviter1", "group1", 50, invited_user_id="new_user")
        self.assertTrue(r1["success"])
        r2 = self.db.add_invite_count("inviter1", "group1", 50, invited_user_id="new_user")
        self.assertFalse(r2["success"])
        self.assertTrue(r2["duplicate"])
        # 不同的人仍可邀请
        r3 = self.db.add_invite_count("inviter1", "group1", 50, invited_user_id="other_user")
        self.assertTrue(r3["success"])

    def test_multiple_invites(self):
        """多次邀请不同的人"""
        self.db.add_invite_count("user1", "group1", reward=50, invited_user_id="u1")
        self.db.add_invite_count("user1", "group1", reward=50, invited_user_id="u2")
        self.db.add_invite_count("user1", "group1", reward=50, invited_user_id="u3")

        user = self.db.get_or_create_user("user1", "group1")
        self.assertEqual(user["invite_count"], 3)
        self.assertEqual(user["points"], 150)

    def test_invite_ranking(self):
        """邀请排行榜"""
        self.db.add_invite_count("user1", "group1", 50, invited_user_id="u1")
        self.db.add_invite_count("user1", "group1", 50, invited_user_id="u2")
        self.db.add_invite_count("user2", "group1", 50, invited_user_id="u3")

    # ---------- 商品管理测试 ----------

    def test_add_item(self):
        """上架商品"""
        result = self.db.add_item("group1", "奶茶", 50, 10, "一杯奶茶")
        self.assertTrue(result["success"])
        self.assertEqual(result["item"]["name"], "奶茶")
        self.assertEqual(result["item"]["price"], 50)

    def test_add_duplicate_item(self):
        """重复上架同名商品"""
        self.db.add_item("group1", "奶茶", 50, 10)
        result = self.db.add_item("group1", "奶茶", 60, 5)
        self.assertFalse(result["success"])
        self.assertIn("已存在", result["error"])

    def test_add_item_multi_group(self):
        """不同群可以有同名商品"""
        r1 = self.db.add_item("group1", "奶茶", 50, 10)
        r2 = self.db.add_item("group2", "奶茶", 60, 5)
        self.assertTrue(r1["success"])
        self.assertTrue(r2["success"])

    def test_remove_item(self):
        """下架商品"""
        self.db.add_item("group1", "奶茶", 50, 10)
        result = self.db.remove_item("group1", "奶茶")
        self.assertTrue(result["success"])
        items = self.db.get_shop_items("group1")
        self.assertEqual(len(items), 0)

    def test_remove_nonexistent_item(self):
        """下架不存在的商品"""
        result = self.db.remove_item("group1", "不存在的商品")
        self.assertFalse(result["success"])

    def test_restock_item(self):
        """补货"""
        self.db.add_item("group1", "奶茶", 50, 10)
        result = self.db.restock_item("group1", "奶茶", 20)
        self.assertTrue(result["success"])
        self.assertEqual(result["new_stock"], 30)

    def test_get_shop_items(self):
        """获取商品列表"""
        self.db.add_item("group1", "奶茶", 50, 10, "好喝")
        self.db.add_item("group1", "咖啡", 30, 5, "提神")
        items = self.db.get_shop_items("group1")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["name"], "奶茶")
        self.assertEqual(items[1]["name"], "咖啡")

    # ---------- 购买测试 ----------

    def test_buy_item_success(self):
        """正常购买"""
        self.db.update_user_points("user1", "group1", 100)
        self.db.add_item("group1", "奶茶", 50, 10)

        result = self.db.buy_item("user1", "group1", "奶茶")
        self.assertTrue(result["success"])
        self.assertEqual(result["item_name"], "奶茶")
        self.assertEqual(result["price"], 50)
        self.assertEqual(result["remaining_points"], 50)

        # 验证库存减少
        item = self.db.get_item_by_name("group1", "奶茶")
        self.assertEqual(item["stock"], 9)

    def test_buy_item_insufficient_points(self):
        """积分不足"""
        self.db.update_user_points("user1", "group1", 30)
        self.db.add_item("group1", "奶茶", 50, 10)

        result = self.db.buy_item("user1", "group1", "奶茶")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "积分不足")
        self.assertEqual(result["need"], 50)
        self.assertEqual(result["have"], 30)
        self.assertEqual(result["lack"], 20)

    def test_buy_item_out_of_stock(self):
        """商品售罄"""
        self.db.update_user_points("user1", "group1", 100)
        self.db.add_item("group1", "奶茶", 50, 1)

        self.db.buy_item("user1", "group1", "奶茶")  # 买走最后一个
        result = self.db.buy_item("user1", "group1", "奶茶")
        self.assertFalse(result["success"])
        self.assertIn("售罄", result["error"])

    def test_buy_nonexistent_item(self):
        """购买不存在的商品"""
        self.db.update_user_points("user1", "group1", 100)
        result = self.db.buy_item("user1", "group1", "不存在的商品")
        self.assertFalse(result["success"])
        self.assertIn("未找到", result["error"])

    def test_buy_item_nonexistent_user(self):
        """未注册的用户购买"""
        self.db.add_item("group1", "奶茶", 50, 10)
        result = self.db.buy_item("unknown_user", "group1", "奶茶")
        self.assertFalse(result["success"])

    def test_multiple_purchases(self):
        """多次购买"""
        self.db.update_user_points("user1", "group1", 200)
        self.db.add_item("group1", "奶茶", 50, 10)
        self.db.add_item("group1", "咖啡", 30, 5)

        r1 = self.db.buy_item("user1", "group1", "奶茶")
        r2 = self.db.buy_item("user1", "group1", "咖啡")
        self.assertTrue(r1["success"])
        self.assertTrue(r2["success"])

        user = self.db.get_or_create_user("user1", "group1")
        self.assertEqual(user["points"], 200 - 50 - 30)  # 120

    # ---------- 排行榜测试 ----------

    def test_leaderboard(self):
        """积分排行榜"""
        self.db.update_user_points("user1", "group1", 100)
        self.db.update_user_points("user2", "group1", 200)
        self.db.update_user_points("user3", "group1", 50)
        self.db.update_user_points("user4", "group2", 999)  # 其他群

        ranking = self.db.get_group_leaderboard("group1")
        self.assertEqual(len(ranking), 3)
        self.assertEqual(ranking[0]["user_id"], "user2")
        self.assertEqual(ranking[0]["points"], 200)
        self.assertEqual(ranking[2]["user_id"], "user3")

    def test_leaderboard_empty(self):
        """空排行榜"""
        ranking = self.db.get_group_leaderboard("group1")
        self.assertEqual(len(ranking), 0)

    def test_leaderboard_limit(self):
        """排行榜人数限制"""
        for i in range(15):
            self.db.update_user_points(f"user{i}", "group1", i * 10)
        ranking = self.db.get_group_leaderboard("group1", limit=5)
        self.assertEqual(len(ranking), 5)
        self.assertEqual(ranking[0]["points"], 140)  # 最高分

    def test_sign_ranking(self):
        """签到排行榜"""
        # 模拟多用户签到
        self.db.update_sign_in("user1", "group1", 10)
        self.db.update_sign_in("user2", "group1", 10)
        self.db.update_sign_in("user1", "group1", 10)  # user1 已签过，不会增加

        ranking = self.db.get_group_sign_ranking("group1")
        self.assertEqual(len(ranking), 2)


class TestPluginFlow(unittest.TestCase):
    """模拟完整插件交互流程"""

    def setUp(self):
        self.db_file = tempfile.mktemp(suffix=".db")
        self.db = PointsDB(self.db_file)
        self.sign_reward = 10
        self.invite_reward = 50

    def tearDown(self):
        try:
            os.unlink(self.db_file)
        except:
            pass

    def test_full_user_journey(self):
        """完整用户旅程：注册 → 签到 → 浏览商城 → 购买 → 查看排行"""
        user_id = "user1"
        group_id = "group1"

        # 1. 签到（第1天 = +1）
        result = self.db.update_sign_in(user_id, group_id, self.sign_reward)
        self.assertTrue(result["success"])
        self.assertEqual(result["user"]["points"], 1)

        # 2. 管理员上架商品
        self.db.add_item(group_id, "奶茶", 50, 10, "一杯奶茶")
        self.db.add_item(group_id, "咖啡", 30, 5, "一杯咖啡")

        # 3. 浏览商城
        items = self.db.get_shop_items(group_id)
        self.assertEqual(len(items), 2)

        # 4. 积分不足购买
        result = self.db.buy_item(user_id, group_id, "奶茶")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "积分不足")

        # 5. 连续签到攒积分（新规则：签到几天得几积分）
        from datetime import timedelta
        import sqlite3
        for day_offset in range(1, 8):  # 连续签8天 = 1+2+...+8 = 36 积分
            yesterday = (datetime.now() - timedelta(days=day_offset)).strftime("%Y-%m-%d")
            conn = sqlite3.connect(self.db_file)
            conn.execute(
                "UPDATE users SET last_sign_date = ? WHERE user_id = ? AND group_id = ?",
                (yesterday, user_id, group_id)
            )
            conn.commit()
            conn.close()
            self.db.update_sign_in(user_id, group_id, self.sign_reward)

        user = self.db.get_or_create_user(user_id, group_id)
        self.assertEqual(user["points"], 36)  # 1+2+...+8 = 36
        self.assertEqual(user["total_sign_days"], 8)

        # 6. 购买成功（36 >= 30）
        result = self.db.buy_item(user_id, group_id, "咖啡")
        self.assertTrue(result["success"])
        self.assertEqual(result["remaining_points"], 6)

        # 7. 查看排行榜
        ranking = self.db.get_group_leaderboard(group_id)
        self.assertEqual(len(ranking), 1)
        self.assertEqual(ranking[0]["user_id"], user_id)

    def test_full_admin_flow(self):
        """完整管理员流程：上架 → 补货 → 加积分 → 扣积分 → 下架"""
        group_id = "group1"

        # 1. 上架
        result = self.db.add_item(group_id, "限量版手办", 200, 3, "限量版")
        self.assertTrue(result["success"])

        # 2. 补货
        result = self.db.restock_item(group_id, "限量版手办", 5)
        self.assertTrue(result["success"])
        self.assertEqual(result["new_stock"], 8)

        # 3. 管理员加积分
        self.db.update_user_points("user1", group_id, 300)
        user = self.db.get_or_create_user("user1", group_id)
        self.assertEqual(user["points"], 300)

        # 4. 管理员扣积分
        self.db.update_user_points("user1", group_id, -50)
        user = self.db.get_or_create_user("user1", group_id)
        self.assertEqual(user["points"], 250)

        # 5. 用户购买
        result = self.db.buy_item("user1", group_id, "限量版手办")
        self.assertTrue(result["success"])
        self.assertEqual(result["remaining_points"], 50)

        # 6. 下架
        result = self.db.remove_item(group_id, "限量版手办")
        self.assertTrue(result["success"])
        items = self.db.get_shop_items(group_id)
        self.assertEqual(len(items), 0)

    def test_invite_reward_flow(self):
        """邀请奖励流程"""
        group_id = "group1"
        inviter_id = "user1"

        # 模拟邀请3个不同的人
        for i in range(3):
            self.db.add_invite_count(inviter_id, group_id, self.invite_reward, invited_user_id=f"new_user_{i}")

        user = self.db.get_or_create_user(inviter_id, group_id)
        self.assertEqual(user["points"], 150)
        self.assertEqual(user["invite_count"], 3)

        # 查看邀请排行
        ranking = self.db.get_group_invite_ranking(group_id)
        self.assertEqual(ranking[0]["user_id"], inviter_id)
        self.assertEqual(ranking[0]["invite_count"], 3)

    def test_concurrent_purchase_race_condition(self):
        """模拟并发购买场景（库存竞态测试）"""
        group_id = "group1"
        self.db.add_item(group_id, "限量商品", 10, 2)  # 只有2个

        # 先给多个用户加积分
        for i in range(5):
            self.db.update_user_points(f"user{i}", group_id, 100)

        # 依次购买（SQLite 串行化）
        results = []
        for i in range(5):
            r = self.db.buy_item(f"user{i}", group_id, "限量商品")
            results.append(r)

        # 只有2个能成功
        success_count = sum(1 for r in results if r["success"])
        self.assertEqual(success_count, 2)

        # 库存归零
        item = self.db.get_item_by_name(group_id, "限量商品")
        self.assertEqual(item["stock"], 0)


class TestAtExtraction(unittest.TestCase):
    """测试 @消息 解析逻辑"""

    def test_extract_at_from_chain(self):
        """从消息链中提取 @目标"""
        chain = [
            MockAt(qq="123456"),
            MockPlain(text=" 100"),
        ]
        # 模拟 _extract_at_qq 的逻辑
        target = ""
        for comp in chain:
            if comp.type == "at":
                qq = str(comp.qq)
                if qq != "all":
                    target = qq
                    break
        self.assertEqual(target, "123456")

    def test_extract_at_skip_all(self):
        """跳过 @全体成员"""
        chain = [
            MockAt(qq="all"),
            MockAt(qq="789"),
        ]
        target = ""
        for comp in chain:
            if comp.type == "at":
                qq = str(comp.qq)
                if qq != "all":
                    target = qq
                    break
        self.assertEqual(target, "789")

    def test_extract_at_empty_chain(self):
        """消息链中没有 @"""
        chain = [MockPlain(text="加积分 100")]
        target = ""
        for comp in chain:
            if comp.type == "at":
                qq = str(comp.qq)
                if qq != "all":
                    target = qq
                    break
        self.assertEqual(target, "")

    def test_extract_at_first_valid(self):
        """提取第一个有效的 @（忽略后续 @）"""
        chain = [
            MockAt(qq="111"),
            MockPlain(text=" "),
            MockAt(qq="222"),
        ]
        target = ""
        for comp in chain:
            if comp.type == "at":
                qq = str(comp.qq)
                if qq != "all":
                    target = qq
                    break
        self.assertEqual(target, "111")


if __name__ == "__main__":
    print("=" * 60)
    print("  积分商城插件 - Mock 测试")
    print("=" * 60)
    unittest.main(verbosity=2)
