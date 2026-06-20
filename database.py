"""
积分商城 - 数据库模块
使用 SQLite 存储用户积分、商品和购买记录
"""

import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from astrbot.api import logger


class PointsDB:
    """积分商城 SQLite 数据库"""

    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        """初始化数据库表"""
        conn = self._get_conn()
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    points INTEGER DEFAULT 0,
                    last_sign_date TEXT DEFAULT '',
                    total_sign_days INTEGER DEFAULT 0,
                    invite_count INTEGER DEFAULT 0,
                    created_at TEXT,
                    updated_at TEXT,
                    PRIMARY KEY (user_id, group_id)
                );

                CREATE TABLE IF NOT EXISTS shop_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    stock INTEGER NOT NULL DEFAULT 0,
                    description TEXT DEFAULT '',
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS purchase_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    item_id INTEGER NOT NULL,
                    item_name TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    purchased_at TEXT
                );

                CREATE TABLE IF NOT EXISTS invited_records (
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    invited_by TEXT NOT NULL,
                    invited_at TEXT,
                    PRIMARY KEY (user_id, group_id)
                );

                CREATE INDEX IF NOT EXISTS idx_users_group ON users(group_id);
                CREATE INDEX IF NOT EXISTS idx_shop_group ON shop_items(group_id);
                CREATE INDEX IF NOT EXISTS idx_purchase_user ON purchase_history(user_id, group_id);
                CREATE INDEX IF NOT EXISTS idx_invited_user ON invited_records(user_id, group_id);
            """)
            conn.commit()
            logger.info("[积分商城] 数据库初始化完成")
        except Exception as e:
            logger.error(f"[积分商城] 数据库初始化失败: {e}")
        finally:
            conn.close()

    # ==================== 用户操作 ====================

    def get_or_create_user(self, user_id: str, group_id: str) -> Dict:
        """获取用户数据，不存在则自动创建"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ? AND group_id = ?",
                (user_id, group_id)
            ).fetchone()

            if row:
                return dict(row)

            # 创建新用户
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                """INSERT INTO users (user_id, group_id, points, last_sign_date,
                   total_sign_days, invite_count, created_at, updated_at)
                   VALUES (?, ?, 0, '', 0, 0, ?, ?)""",
                (user_id, group_id, now, now)
            )
            conn.commit()
            return {
                "user_id": user_id,
                "group_id": group_id,
                "points": 0,
                "last_sign_date": "",
                "total_sign_days": 0,
                "invite_count": 0,
                "created_at": now,
                "updated_at": now
            }
        finally:
            conn.close()

    def update_user_points(self, user_id: str, group_id: str, delta: int) -> int:
        """更新用户积分，返回更新后的积分余额"""
        conn = self._get_conn()
        try:
            user = self.get_or_create_user(user_id, group_id)
            new_points = user["points"] + delta
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                "UPDATE users SET points = ?, updated_at = ? WHERE user_id = ? AND group_id = ?",
                (new_points, now, user_id, group_id)
            )
            conn.commit()
            return new_points
        finally:
            conn.close()

    def update_sign_in(self, user_id: str, group_id: str, reward: int) -> dict:
        """执行签到，返回签到结果"""
        conn = self._get_conn()
        try:
            user = self.get_or_create_user(user_id, group_id)
            today = datetime.now().strftime("%Y-%m-%d")

            if user["last_sign_date"] == today:
                return {"success": False, "user": user}

            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            new_days = user["total_sign_days"] + 1
            new_points = user["points"] + new_days  # 签到几天得几积分
            conn.execute(
                """UPDATE users SET points = ?, last_sign_date = ?,
                   total_sign_days = ?, updated_at = ?
                   WHERE user_id = ? AND group_id = ?""",
                (new_points, today, new_days, now, user_id, group_id)
            )
            conn.commit()

            user["points"] = new_points
            user["last_sign_date"] = today
            user["total_sign_days"] = new_days
            return {"success": True, "user": user, "reward": new_days}
        finally:
            conn.close()

    def add_invite_count(
        self, user_id: str, group_id: str, reward: int, invited_user_id: str = ""
    ) -> dict:
        """增加邀请计数和积分。

        当传入 invited_user_id 时，会检查该用户是否已在当前群被邀请过。
        已邀请过则不再发放奖励。

        返回: {"success": bool, "new_points": int, "duplicate": bool}
        """
        conn = self._get_conn()
        try:
            # 查重：该用户是否已被邀请过
            if invited_user_id:
                existing = conn.execute(
                    "SELECT 1 FROM invited_records WHERE user_id = ? AND group_id = ?",
                    (invited_user_id, group_id),
                ).fetchone()
                if existing:
                    user = self.get_or_create_user(user_id, group_id)
                    return {
                        "success": False,
                        "duplicate": True,
                        "new_points": user["points"],
                    }

            user = self.get_or_create_user(user_id, group_id)
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            new_points = user["points"] + reward
            new_count = user["invite_count"] + 1
            conn.execute(
                """UPDATE users SET points = ?, invite_count = ?, updated_at = ?
                   WHERE user_id = ? AND group_id = ?""",
                (new_points, new_count, now, user_id, group_id),
            )

            if invited_user_id:
                conn.execute(
                    """INSERT INTO invited_records (user_id, group_id, invited_by, invited_at)
                       VALUES (?, ?, ?, ?)""",
                    (invited_user_id, group_id, user_id, now),
                )

            conn.commit()
            return {"success": True, "new_points": new_points, "duplicate": False}
        finally:
            conn.close()

    def get_group_leaderboard(self, group_id: str, limit: int = 10) -> List[Dict]:
        """获取群积分排行榜"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT user_id, points, total_sign_days, invite_count
                   FROM users WHERE group_id = ? AND points > 0
                   ORDER BY points DESC LIMIT ?""",
                (group_id, limit)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_group_sign_ranking(self, group_id: str, limit: int = 10) -> List[Dict]:
        """获取群签到排行榜"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT user_id, total_sign_days, points
                   FROM users WHERE group_id = ? AND total_sign_days > 0
                   ORDER BY total_sign_days DESC LIMIT ?""",
                (group_id, limit)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_group_invite_ranking(self, group_id: str, limit: int = 10) -> List[Dict]:
        """获取群邀请排行榜"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT user_id, invite_count, points
                   FROM users WHERE group_id = ? AND invite_count > 0
                   ORDER BY invite_count DESC LIMIT ?""",
                (group_id, limit)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # ==================== 商品操作 ====================

    def add_item(self, group_id: str, name: str, price: int, stock: int, description: str = "") -> dict:
        """上架商品"""
        conn = self._get_conn()
        try:
            # 检查同名商品
            existing = conn.execute(
                "SELECT id FROM shop_items WHERE group_id = ? AND name = ? AND is_active = 1",
                (group_id, name)
            ).fetchone()
            if existing:
                return {"success": False, "error": f"商品「{name}」已存在"}

            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cursor = conn.execute(
                """INSERT INTO shop_items (group_id, name, price, stock, description, is_active, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 1, ?, ?)""",
                (group_id, name, price, stock, description, now, now)
            )
            conn.commit()
            return {
                "success": True,
                "item": {
                    "id": cursor.lastrowid,
                    "name": name,
                    "price": price,
                    "stock": stock,
                    "description": description
                }
            }
        finally:
            conn.close()

    def remove_item(self, group_id: str, name: str) -> dict:
        """下架商品（软删除）"""
        conn = self._get_conn()
        try:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            result = conn.execute(
                "UPDATE shop_items SET is_active = 0, updated_at = ? WHERE group_id = ? AND name = ? AND is_active = 1",
                (now, group_id, name)
            )
            conn.commit()
            if result.rowcount > 0:
                return {"success": True}
            return {"success": False, "error": f"未找到商品「{name}」"}
        finally:
            conn.close()

    def restock_item(self, group_id: str, name: str, amount: int) -> dict:
        """商品补货"""
        conn = self._get_conn()
        try:
            item = conn.execute(
                "SELECT * FROM shop_items WHERE group_id = ? AND name = ? AND is_active = 1",
                (group_id, name)
            ).fetchone()
            if not item:
                return {"success": False, "error": f"未找到商品「{name}」"}

            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            new_stock = item["stock"] + amount
            conn.execute(
                "UPDATE shop_items SET stock = ?, updated_at = ? WHERE id = ?",
                (new_stock, now, item["id"])
            )
            conn.commit()
            return {"success": True, "name": name, "new_stock": new_stock}
        finally:
            conn.close()

    def get_shop_items(self, group_id: str) -> List[Dict]:
        """获取群商城商品列表"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT id, name, price, stock, description FROM shop_items
                   WHERE group_id = ? AND is_active = 1 AND stock > 0
                   ORDER BY id""",
                (group_id,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_item_by_name(self, group_id: str, name: str) -> Optional[Dict]:
        """按名称查找商品"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                """SELECT id, name, price, stock, description FROM shop_items
                   WHERE group_id = ? AND name = ? AND is_active = 1""",
                (group_id, name)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    # ==================== 购买操作 ====================

    def buy_item(self, user_id: str, group_id: str, item_name: str) -> dict:
        """购买商品（原子操作）"""
        conn = self._get_conn()
        try:
            # 获取用户
            user = conn.execute(
                "SELECT * FROM users WHERE user_id = ? AND group_id = ?",
                (user_id, group_id)
            ).fetchone()

            if not user:
                return {"success": False, "error": "用户不存在，请先签到"}

            # 获取商品
            item = conn.execute(
                """SELECT * FROM shop_items WHERE group_id = ? AND name = ? AND is_active = 1""",
                (group_id, item_name)
            ).fetchone()

            if not item:
                return {"success": False, "error": f"未找到商品「{item_name}」"}

            if item["stock"] <= 0:
                return {"success": False, "error": f"商品「{item['name']}」已售罄"}

            if user["points"] < item["price"]:
                return {
                    "success": False,
                    "error": "积分不足",
                    "need": item["price"],
                    "have": user["points"],
                    "lack": item["price"] - user["points"]
                }

            # 执行购买
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            new_points = user["points"] - item["price"]
            new_stock = item["stock"] - 1

            conn.execute(
                "UPDATE users SET points = ?, updated_at = ? WHERE user_id = ? AND group_id = ?",
                (new_points, now, user_id, group_id)
            )
            conn.execute(
                "UPDATE shop_items SET stock = ?, updated_at = ? WHERE id = ?",
                (new_stock, now, item["id"])
            )
            conn.execute(
                """INSERT INTO purchase_history (user_id, group_id, item_id, item_name, price, purchased_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (user_id, group_id, item["id"], item["name"], item["price"], now)
            )
            conn.commit()

            return {
                "success": True,
                "item_name": item["name"],
                "price": item["price"],
                "remaining_points": new_points
            }
        except Exception as e:
            conn.rollback()
            return {"success": False, "error": str(e)}
        finally:
            conn.close()

    def close(self):
        """关闭数据库（清理资源）"""
        pass  # SQLite 每次操作后自动关闭连接
