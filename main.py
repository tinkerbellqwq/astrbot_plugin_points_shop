"""
积分商城插件
功能：签到获积分 | 邀请入群奖励 | 管理员上架商品 | 积分购买商品 | 排行榜
数据：SQLite（data/plugin_data/astrbot_plugin_points_shop/points.db）
配置：通过 WebUI 的 _conf_schema.json 可视化配置
"""

import re
from pathlib import Path

import astrbot.api.message_components as Comp
from astrbot.api import logger
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star
from astrbot.core.utils.astrbot_path import get_astrbot_data_path

from .database import PointsDB


class PointsShopPlugin(Star):
    """积分商城插件"""

    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.config = config or {}

        # 数据库路径
        data_dir = Path(get_astrbot_data_path()) / "plugin_data" / "astrbot_plugin_points_shop"
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db = PointsDB(str(data_dir / "points.db"))

        # 从配置读取奖励数值（有默认值兜底）
        self.sign_reward = self.config.get("sign_reward", 10)
        self.invite_reward = self.config.get("invite_reward", 50)
        self.leaderboard_limit = self.config.get("leaderboard_limit", 10)

        logger.info("[积分商城] 插件加载完成 | 签到奖励={} 邀请奖励={}".format(
            self.sign_reward, self.invite_reward
        ))

    # ==================== 工具方法 ====================

    def _extract_at_qq(self, event: AstrMessageEvent) -> str:
        """从消息链或消息文本中提取 @目标 或直接输入的 QQ 号"""
        # 消息链中的 @ 组件（用 isinstance 避免 ComponentType 枚举比较问题）
        for comp in event.get_messages():
            if isinstance(comp, Comp.At):
                qq = str(comp.qq)
                if qq != "all":
                    return qq
        # 消息文本中用正则提取 QQ 号（处理 @菲比(1446116739) 格式）
        text = event.get_message_str() or ""
        m = re.search(r'\d{5,}', text)
        if m:
            return m.group()
        return ""

    def _resolve_target_and_amount(
        self, event: AstrMessageEvent, amount: object
    ) -> tuple[str, int | None]:
        """解析目标 QQ 和数量，处理框架未解析 amount 的情况"""
        # 框架传来可能是 str，统一转 int
        amount_int: int | None = None
        if amount is not None:
            try:
                amount_int = int(amount)
            except (ValueError, TypeError):
                pass

        target = self._extract_at_qq(event)
        if not target:
            return "", amount_int

        # 已解析到有效数量 → 直接返回
        if amount_int is not None and amount_int > 0:
            return target, amount_int

        # 数量无效 → 从消息文本中兜底提取
        # 场景：框架因 At 组件未解析出 amount，或直接输入 QQ 号时数量被误当作 QQ
        text = event.get_message_str() or ""
        for prefix in ("加积分", "增加积分", "扣积分"):
            if text.strip().startswith(prefix):
                text = text.strip()[len(prefix):].strip()
                break

        for part in text.split():
            cleaned = part.strip()
            if cleaned.isdigit() and cleaned != target:
                return target, int(cleaned)

        return target, amount_int

    # ==================== 入群事件监听 ====================

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def on_group_increase(self, event: AstrMessageEvent):
        """监听 group_increase 事件，给邀请人发放积分"""
        raw_msg = event.message_obj.raw_message
        if not raw_msg or raw_msg.get("notice_type") != "group_increase":
            return
        if raw_msg.get("sub_type") != "invite":
            return

        operator_id = str(raw_msg.get("operator_id", ""))
        group_id = str(raw_msg.get("group_id", ""))
        user_id = str(raw_msg.get("user_id", ""))

        if not operator_id or not group_id:
            return

        new_points = self.db.add_invite_count(operator_id, group_id, self.invite_reward, invited_user_id=user_id)
        if not new_points["success"]:
            if new_points.get("duplicate"):
                logger.info(f"[积分商城] {user_id} 已被邀请过，跳过奖励")
            return

        logger.info(f"[积分商城] {operator_id} 邀请 {user_id} 入群，+{self.invite_reward} 积分，当前 {new_points['new_points']}")

        yield event.chain_result([
            Comp.At(qq=operator_id),
            Comp.Plain(f" 成功邀请新成员入群！+{self.invite_reward} 积分")
        ])

    # ==================== 用户指令 ====================

    @filter.command("签到")
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_sign_in(self, event: AstrMessageEvent):
        """每日签到获取积分"""
        result = self.db.update_sign_in(event.get_sender_id(), event.message_obj.group_id, self.sign_reward)

        if result["success"]:
            u = result["user"]
            yield event.plain_result(
                f"✅ 签到成功！+{result['reward']} 积分\n"
                f"当前积分：{u['points']} 点\n"
                f"累计签到：{u['total_sign_days']} 天"
            )
        else:
            u = result["user"]
            yield event.plain_result(
                f"你今天已经签到过了！\n"
                f"当前积分：{u['points']} 点\n"
                f"累计签到：{u['total_sign_days']} 天"
            )

    @filter.command("积分", alias={"我的积分", "查询积分"})
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_query_points(self, event: AstrMessageEvent):
        """查询积分（支持 @查询他人）"""
        target_id = self._extract_at_qq(event) or event.get_sender_id()
        group_id = event.message_obj.group_id
        user = self.db.get_or_create_user(target_id, group_id)

        is_self = (target_id == event.get_sender_id())
        prefix = "你的" if is_self else f"TA 的"
        yield event.plain_result(
            f"📊 {prefix}积分信息\n"
            f"当前积分：{user['points']} 点\n"
            f"累计签到：{user['total_sign_days']} 天\n"
            f"邀请人数：{user['invite_count']} 人"
        )

    @filter.command("商城", alias={"商店", "商品列表"})
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_view_shop(self, event: AstrMessageEvent):
        """查看商城商品"""
        items = self.db.get_shop_items(event.message_obj.group_id)

        if not items:
            yield event.plain_result("🛒 商城暂时还没有商品哦~")
            return

        msg = "🛒 商城商品列表\n" + "─" * 15 + "\n"
        for i, item in enumerate(items, 1):
            msg += (
                f"{i}. {item['name']}\n"
                f"   💰 {item['price']} 积分 | 📦 库存 {item['stock']} 件\n"
                f"   📝 {item.get('description', '无')}\n\n"
            )
        msg += "─" * 15 + "\n发送 /购买 <商品名称> 来购买"
        yield event.plain_result(msg)

    @filter.command("购买")
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_buy_item(self, event: AstrMessageEvent, item_name: str = None):
        """购买商品"""
        if not item_name:
            yield event.plain_result("请指定商品名称\n用法：/购买 <商品名称>")
            return

        result = self.db.buy_item(event.get_sender_id(), event.message_obj.group_id, item_name)

        if result["success"]:
            yield event.plain_result(
                f"🎉 购买成功！\n"
                f"商品：{result['item_name']}\n"
                f"花费：{result['price']} 积分\n"
                f"剩余积分：{result['remaining_points']} 点"
            )
        elif result["error"] == "积分不足":
            yield event.plain_result(
                f"❌ 积分不足！\n"
                f"需要：{result['need']} 积分 | 当前：{result['have']} 积分\n"
                f"还差：{result['lack']} 积分"
            )
        else:
            yield event.plain_result(f"❌ {result['error']}")

    @filter.command("排行榜", alias={"积分排行", "排名"})
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_leaderboard(self, event: AstrMessageEvent):
        """积分排行榜"""
        users = self.db.get_group_leaderboard(event.message_obj.group_id, self.leaderboard_limit)
        yield event.plain_result(self._format_ranking("🏆 积分排行榜", users, "points", "积分"))

    @filter.command("签到记录", alias={"签到统计"})
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_sign_ranking(self, event: AstrMessageEvent):
        """签到排行榜"""
        users = self.db.get_group_sign_ranking(event.message_obj.group_id, self.leaderboard_limit)
        yield event.plain_result(self._format_ranking("📅 签到排行榜", users, "total_sign_days", "天"))

    @filter.command("邀请榜", alias={"邀请排行"})
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_invite_ranking(self, event: AstrMessageEvent):
        """邀请排行榜"""
        users = self.db.get_group_invite_ranking(event.message_obj.group_id, self.leaderboard_limit)
        yield event.plain_result(self._format_ranking("🎯 邀请排行榜", users, "invite_count", "人"))

    def _format_ranking(self, title: str, users: list, field: str, unit: str) -> str:
        """格式化排行榜"""
        if not users:
            return title.replace("🏆 ", "").replace("📅 ", "").replace("🎯 ", "") + "还没有数据哦~"

        medals = ["🥇", "🥈", "🥉"]
        msg = f"{title}\n" + "─" * 15 + "\n"
        for i, u in enumerate(users):
            prefix = medals[i] if i < 3 else f"{i + 1}."
            msg += f"{prefix} {u['user_id']} - {u[field]} {unit}\n"
        msg += "─" * 15
        return msg

    # ==================== 管理员指令 ====================

    @filter.command("上架")
    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_add_item(self, event: AstrMessageEvent, name: str = None, price: int = None, stock: int = None, *, description: str = ""):
        """上架商品"""
        if not name or price is None or stock is None:
            yield event.plain_result("用法：/上架 <名称> <价格> <库存> [描述]\n示例：/上架 奶茶 50 10 一杯奶茶")
            return
        if price <= 0 or stock <= 0:
            yield event.plain_result("价格和库存必须大于 0")
            return

        result = self.db.add_item(event.message_obj.group_id, name, price, stock, description)
        if result["success"]:
            yield event.plain_result(
                f"✅ 上架成功！\n"
                f"名称：{name} | 💰 {price} 积分 | 📦 {stock} 件"
            )
        else:
            yield event.plain_result(f"❌ {result['error']}")

    @filter.command("下架")
    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_remove_item(self, event: AstrMessageEvent, name: str = None):
        """下架商品"""
        if not name:
            yield event.plain_result("用法：/下架 <商品名称>")
            return
        result = self.db.remove_item(event.message_obj.group_id, name)
        yield event.plain_result(f"✅ 已下架「{name}」" if result["success"] else f"❌ {result['error']}")

    @filter.command("补货")
    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_restock(self, event: AstrMessageEvent, name: str = None, amount: int = None):
        """商品补货"""
        if not name or amount is None or amount <= 0:
            yield event.plain_result("用法：/补货 <商品名称> <数量>")
            return
        result = self.db.restock_item(event.message_obj.group_id, name, amount)
        if result["success"]:
            yield event.plain_result(f"✅ 补货成功！{result['name']} 当前库存 {result['new_stock']} 件")
        else:
            yield event.plain_result(f"❌ {result['error']}")

    @filter.command("加积分", alias={"增加积分"})
    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_add_points(self, event: AstrMessageEvent, amount: int = None):
        """给用户加积分（支持 @目标用户 或 直接输入 QQ 号）"""
        target_id, amount = self._resolve_target_and_amount(event, amount)
        if not target_id:
            yield event.plain_result("用法：/加积分 @用户 <数量>\n示例：/加积分 @张三 100")
            return
        if amount is None or amount <= 0:
            yield event.plain_result("积分数量必须大于 0")
            return

        new_points = self.db.update_user_points(target_id, event.message_obj.group_id, amount)
        yield event.chain_result([
            Comp.At(qq=target_id),
            Comp.Plain(f" +{amount} 积分 | 当前：{new_points} 点")
        ])

    @filter.command("扣积分")
    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_remove_points(self, event: AstrMessageEvent, amount: int = None):
        """扣除用户积分（支持 @目标用户 或 直接输入 QQ 号）"""
        target_id, amount = self._resolve_target_and_amount(event, amount)
        if not target_id:
            yield event.plain_result("用法：/扣积分 @用户 <数量>\n示例：/扣积分 @张三 100")
            return
        if amount is None or amount <= 0:
            yield event.plain_result("积分数量必须大于 0")
            return

        group_id = event.message_obj.group_id
        user = self.db.get_or_create_user(target_id, group_id)

        if not self.config.get("allow_negative_points", False) and user["points"] < amount:
            yield event.plain_result(
                f"❌ 积分不足！\n"
                f"当前：{user['points']} | 要扣：{amount}"
            )
            return

        new_points = self.db.update_user_points(target_id, group_id, -amount)
        yield event.chain_result([
            Comp.At(qq=target_id),
            Comp.Plain(f" -{amount} 积分 | 剩余：{new_points} 点")
        ])

    @filter.command("积分帮助", alias={"商城帮助"})
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def cmd_help(self, event: AstrMessageEvent):
        """查看帮助"""
        yield event.plain_result(
            f"📖 积分商城帮助\n"
            f"{'─' * 15}\n"
            f"【用户指令】\n"
            f"/签到 - 每日签到获取积分（累计签到几天就得几积分）\n"
            f"/积分 [@用户] - 查询积分\n"
            f"/商城 - 浏览商品\n"
            f"/购买 <商品名> - 购买商品\n"
            f"/排行榜 - 积分排行\n"
            f"/签到记录 - 签到排行\n"
            f"/邀请榜 - 邀请排行\n"
            f"{'─' * 15}\n"
            f"【管理员指令】\n"
            f"/上架 <名称> <价格> <库存> [描述]\n"
            f"/下架 <名称>\n"
            f"/补货 <名称> <数量>\n"
            f"/加积分 @用户 <数量>\n"
            f"/扣积分 @用户 <数量>\n"
            f"{'─' * 15}\n"
            f"💡 邀请好友入群自动 +{self.invite_reward} 积分"
        )

    async def terminate(self):
        self.db.close()
        logger.info("[积分商城] 插件已卸载")
