import requests
import json
import os
import logging
from datetime import datetime, date
from typing import List, Dict, Any, Optional, Tuple

from dataclasses import dataclass, field
from flask import Flask, render_template, request, jsonify

# --- 配置与初始化 ---

# 配置日志记录
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# API 认证信息
API_USER = os.environ.get("RATEACUITY_API_USER")
API_PASS = os.environ.get("RATEACUITY_API_PASS")

if not API_USER or not API_PASS:
    logger.critical("环境变量 RATEACUITY_API_USER 或 RATEACUITY_API_PASS 未设置!")
    AUTH_PARAMS = {"p1": "INVALID_USER", "p2": "INVALID_PASS"}
else:
    AUTH_PARAMS = {"p1": API_USER, "p2": API_PASS}

# API 基础 URL
RATEACUITY_BASE_URL = "https://secure.rateacuity.com/RateAcuityJSONAPI/api"

# API 端点常量
UTILITY_ENDPOINT = f"{RATEACUITY_BASE_URL}/utility"
UTILITY_BY_ZIP_BASE_ENDPOINT = f"{RATEACUITY_BASE_URL}/utilitybyzip"
SCHEDULE_BY_UTILITY_BASE_ENDPOINT = f"{RATEACUITY_BASE_URL}/schedule"
SCHEDULE_DETAIL_TIP_BASE_ENDPOINT = f"{RATEACUITY_BASE_URL}/scheduledetailtip"

# 缓存配置常量
UTILITY_CACHE_FILE = "data/utility_cache.json"
SCHEDULE_CACHE_DIR = "data/schedules"  # Schedule 列表缓存子目录
DETAIL_CACHE_DIR = "data/details"  # Schedule 详情缓存子目录

# --- Schedule 详情表格映射 ---
SCHEDULE_TABLES: Dict[str, str] = {
    "Schedule_Table": "基本信息",
    "ServiceCharge_Table": "服务费",
    "OtherCharges_Table": "其他费用",
    "EnergyTime_Table": "分时能源费用 (Energy Time)",
    "IncrementalEnergy_Table": "分段能源费用 (Incremental Energy)",
    "Energy_Table": "固定能源费用 (Energy)",
    "DemandTime_Table": "分时需求费用 (Demand Time)",
    "IncrementalDemand_Table": "分段需求费用 (Incremental Demand)",
    "Demand_Table": "固定需求费用 (Demand)",
    "ReactiveDemand_Table": "无功需求费用",
    "Notes_Table": "说明/备注",
    "TaxInfo_Table": "税务信息",
    "Percentages_Table": "百分比费用",
    "ModifiesSchedule_Table": "修改的套餐 (关联)",
}

# --- 数据模型 (Dataclasses) ---


@dataclass
class UtilityModel:
    """电力公司模型"""

    UtilityID: str
    UtilityName: str
    State: str


@dataclass
class ScheduleModel:
    """服务套餐简略信息模型"""

    ScheduleID: str
    ScheduleName: str
    ScheduleDescription: str
    UseType: str
    EffectiveDate: str
    MinDemand: str = ""
    MaxDemand: str = ""


@dataclass
class APIResult:
    """API 调用结果封装"""

    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    status_code: int = 200


# --- 服务层 (Service Layer) ---


class RateAcuityService:
    """封装所有 RateAcuity API 交互、缓存和数据处理逻辑"""

    def __init__(self, auth_params: Dict[str, str], utility_cache_file: str) -> None:
        self.auth_params = auth_params
        self.utility_cache_file = utility_cache_file

    # --- 通用缓存辅助函数 ---

    def _get_cache_path(self, cache_type: str, item_id: str) -> str:
        """根据类型和ID生成缓存文件路径。"""
        if cache_type == "utility_list":
            return os.path.join(SCHEDULE_CACHE_DIR, f"utility_{item_id}.json")
        elif cache_type == "schedule_detail":
            return os.path.join(DETAIL_CACHE_DIR, f"schedule_{item_id}.json")
        return ""

    def _load_data_from_cache(self, file_path: str) -> Optional[Dict[str, Any]]:
        """从本地文件加载 JSON 数据。"""
        if not os.path.exists(file_path):
            return None
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            logger.info(f"缓存命中：成功加载文件 {file_path}")
            return data
        except Exception as e:
            logger.error(f"加载缓存文件 {file_path} 失败: {e}")
            # 如果加载失败，删除损坏的文件，强制重新查询
            try:
                os.remove(file_path)
            except OSError:
                logger.warning(f"无法删除损坏的缓存文件: {file_path}")
            return None

    def _save_data_to_cache(self, file_path: str, raw_data: Dict[str, Any]) -> None:
        """将原始 JSON 数据保存到指定路径。"""
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(raw_data, f, indent=2, ensure_ascii=False)
            logger.info(f"成功将数据保存到缓存文件: {file_path}")
        except Exception as e:
            logger.error(f"保存缓存文件 {file_path} 失败: {e}")

    # --- Utility 列表缓存 (每日更新策略) ---

    def _is_utility_cache_current(self) -> bool:
        """检查 Utility 列表的缓存是否为当天最新。"""
        if not os.path.exists(self.utility_cache_file):
            return False
        try:
            file_timestamp = os.path.getmtime(self.utility_cache_file)
            file_date = datetime.fromtimestamp(file_timestamp).date()
            return file_date == date.today()
        except Exception as e:
            logger.error(f"检查 Utility 缓存时间失败: {e}")
            return False

    def _load_utilities_from_cache(self) -> List[UtilityModel]:
        """从本地文件加载 Utility 数据。"""
        try:
            with open(self.utility_cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            utilities = [UtilityModel(**u) for u in data.get("Utility", [])]
            logger.info(f"从 Utility 缓存加载了 {len(utilities)} 条数据。")
            return utilities
        except Exception as e:
            logger.error(f"加载 Utility 缓存失败: {e}")
            return []

    def _save_utilities_to_cache(self, raw_data: Dict[str, Any]) -> None:
        """将 Utility 列表保存到文件。"""
        os.makedirs(os.path.dirname(self.utility_cache_file), exist_ok=True)
        try:
            with open(self.utility_cache_file, "w", encoding="utf-8") as f:
                json.dump(raw_data, f, indent=2, ensure_ascii=False)
            logger.info(
                f"成功将新 Utility 数据保存到缓存文件: {self.utility_cache_file}"
            )
        except Exception as e:
            logger.error(f"保存 Utility 缓存文件失败: {e}")

    # --- Utility 列表获取 (主页加载) ---
    def get_all_aggregated_utilities(
        self,
    ) -> Tuple[Dict[str, List[Dict[str, str]]], Optional[str]]:
        utilities_list: List[UtilityModel] = []
        error_msg: Optional[str] = None

        if self._is_utility_cache_current():
            utilities_list = self._load_utilities_from_cache()

        if not utilities_list:
            logger.info("尝试从 API 获取 Utility 数据...")
            try:
                response = requests.get(UTILITY_ENDPOINT, params=self.auth_params)
                response.raise_for_status()
                raw_data = response.json()
                utilities_data = raw_data.get("Utility", [])
                utilities_list = [UtilityModel(**u) for u in utilities_data]
                if utilities_list:
                    self._save_utilities_to_cache(raw_data)
                    logger.info(
                        f"成功从 API 获取 {len(utilities_list)} 条 Utility 数据。"
                    )
            except requests.exceptions.RequestException as e:
                logger.error(f"API 请求失败: {e}. 尝试加载旧缓存.")
                utilities_list = self._load_utilities_from_cache()
                if not utilities_list:
                    error_msg = f"致命错误：无法获取或加载 Utility 数据: {e}"
            except Exception as e:
                logger.error(f"Utility 数据处理失败: {e}")
                error_msg = f"Utility 数据处理失败: {e}"

        if error_msg:
            return {}, error_msg

        aggregated_utilities: Dict[str, List[Dict[str, str]]] = {}
        for utility in utilities_list:
            state = utility.State
            if state not in aggregated_utilities:
                aggregated_utilities[state] = []
            aggregated_utilities[state].append(utility.__dict__)

        sorted_states = sorted(aggregated_utilities.keys())
        final_result = {
            state: sorted(aggregated_utilities[state], key=lambda x: x["UtilityName"])
            for state in sorted_states
        }
        return final_result, None

    def search_utilities_by_zip(self, zipcode: str) -> APIResult:
        logger.info(f"Service: 正在按 ZIP 码 {zipcode} 查询 Utility。")
        zip_endpoint = f"{UTILITY_BY_ZIP_BASE_ENDPOINT}/{zipcode}"

        try:
            response = requests.get(zip_endpoint, params=self.auth_params)
            response.raise_for_status()
            raw_data = response.json()

            utilities_data = raw_data.get("Utility")
            if not utilities_data:
                return APIResult(
                    error=f"邮政编码 {zipcode} 未找到匹配的 Utility。", status_code=404
                )
            if isinstance(utilities_data, dict):
                utilities_data = [utilities_data]

            utilities_list = [UtilityModel(**u) for u in utilities_data]
            formatted_utilities = [u.__dict__ for u in utilities_list]
            return APIResult(data={"utilities": formatted_utilities}, status_code=200)

        except requests.exceptions.HTTPError as e:
            error_details = response.json().get(
                "errorMessage", f"HTTP 错误: {response.status_code}"
            )
            return APIResult(error=error_details, status_code=response.status_code)
        except Exception as e:
            logger.error(f"ZIP 码查询内部错误: {e}")
            return APIResult(error=f"ZIP 码查询发生内部错误: {e}", status_code=500)

    # --- Schedule 列表获取 ---
    def get_schedules_by_utility_id(self, utility_id: str) -> APIResult:
        """按 Utility ID 查询 Schedule，并按 UseType 聚合 (优先使用永久缓存)。"""
        logger.info(f"Service: 正在查询 Schedule 列表, Utility ID: {utility_id}")
        cache_path = self._get_cache_path("utility_list", utility_id)
        raw_data = self._load_data_from_cache(cache_path)

        # 1. 缓存未命中，调用 API 并缓存
        if raw_data is None:
            schedule_endpoint = f"{SCHEDULE_BY_UTILITY_BASE_ENDPOINT}/{utility_id}"
            logger.info(f"缓存未命中 ({cache_path})，调用 Schedule API...")
            try:
                response = requests.get(schedule_endpoint, params=self.auth_params)
                response.raise_for_status()
                raw_data = response.json()
                self._save_data_to_cache(cache_path, raw_data)  # 永久缓存原始响应
            except requests.exceptions.HTTPError as e:
                error_details = response.json().get(
                    "errorMessage", f"HTTP 错误: {response.status_code}"
                )
                return APIResult(error=error_details, status_code=response.status_code)
            except Exception as e:
                logger.error(f"API 调用失败: {e}")
                return APIResult(error=f"API 调用失败: {e}", status_code=500)

        # 2. 处理数据 (缓存命中或 API 返回)
        SCHEDULE_MODEL_KWARGS = set(ScheduleModel.__annotations__.keys())
        schedules_list = (
            raw_data.get("Schedule", []) if isinstance(raw_data, dict) else []
        )

        if not schedules_list:
            return APIResult(
                error=f"Utility ID **{utility_id}** 未找到任何电力服务套餐。",
                status_code=404,
            )

        schedules: List[ScheduleModel] = []
        for s in schedules_list:
            if not isinstance(s, dict):
                continue
            try:
                filtered_s = {k: v for k, v in s.items() if k in SCHEDULE_MODEL_KWARGS}
                schedules.append(ScheduleModel(**filtered_s))
            except TypeError as err:
                logger.warning(f"跳过无效 Schedule 数据: {s}. 错误: {err}")

        aggregated_schedules: Dict[str, List[Dict[str, str]]] = {}
        for schedule in schedules:
            use_type = schedule.UseType or "OTHER"
            if use_type not in aggregated_schedules:
                aggregated_schedules[use_type] = []
            aggregated_schedules[use_type].append(schedule.__dict__)

        sorted_aggregated_schedules = {
            use_type: sorted(schedules, key=lambda x: x["ScheduleName"])
            for use_type, schedules in aggregated_schedules.items()
        }
        return APIResult(
            data={"schedules": sorted_aggregated_schedules}, status_code=200
        )

    # --- Schedule 详情获取 ---
    def get_schedule_details(self, schedule_id: str) -> APIResult:
        """获取单个 Schedule 的所有详细信息 (优先使用永久缓存)。"""
        logger.info(f"Service: 正在查询 Schedule 详情, ID: {schedule_id}")
        cache_path = self._get_cache_path("schedule_detail", schedule_id)
        raw_data = self._load_data_from_cache(cache_path)

        # 1. 缓存未命中，调用 API 并缓存
        if raw_data is None:
            endpoint = f"{SCHEDULE_DETAIL_TIP_BASE_ENDPOINT}/{schedule_id}"
            logger.info(f"缓存未命中 ({cache_path})，调用 Schedule Detail TIP API...")
            try:
                response = requests.get(endpoint, params=self.auth_params)
                response.raise_for_status()
                raw_data = response.json()
                self._save_data_to_cache(cache_path, raw_data)  # 永久缓存原始响应
            except requests.exceptions.HTTPError as e:
                error_details = response.json().get(
                    "errorMessage", f"HTTP 错误: {response.status_code}"
                )
                return APIResult(error=error_details, status_code=response.status_code)
            except Exception as e:
                logger.error(f"API 调用失败: {e}")
                return APIResult(error=f"API 调用失败: {e}", status_code=500)

        # 2. 处理数据 (缓存命中或 API 返回)
        if (
            not isinstance(raw_data, list)
            or not raw_data
            or not isinstance(raw_data[0], dict)
        ):
            return APIResult(
                error=f"Schedule ID **{schedule_id}** 未找到任何详细数据。",
                status_code=404,
            )

        data_container = raw_data[0]
        all_details: Dict[str, List[Dict[str, Any]]] = {}

        # 提取所有预定义的表格
        for table_name in SCHEDULE_TABLES.keys():
            table_data = data_container.get(table_name, [])
            if isinstance(table_data, dict):
                all_details[table_name] = [table_data]
            else:
                all_details[table_name] = table_data

        if not any(all_details.values()):
            return APIResult(
                error=f"Schedule ID **{schedule_id}** 未找到任何有效详细数据。",
                status_code=404,
            )

        return APIResult(data=all_details, status_code=200)


# --- Flask 应用初始化与路由定义 ---

rate_acuity_service = RateAcuityService(AUTH_PARAMS, UTILITY_CACHE_FILE)
app = Flask(__name__)

# --- 视图函数 ---


@app.route("/", methods=["GET"])
def index() -> str:
    utilities_data, error_msg = rate_acuity_service.get_all_aggregated_utilities()
    return render_template(
        "index.html",
        utilities_by_state=utilities_data,
        general_error_message=error_msg,
        schedule_tables_map=SCHEDULE_TABLES,
    )


@app.route("/api/utility/zip/<zipcode>", methods=["GET"])
def api_utility_by_zip(zipcode: str) -> Tuple[Dict[str, Any], int]:
    result = rate_acuity_service.search_utilities_by_zip(zipcode)
    if result.error:
        return jsonify({"error": result.error}), result.status_code
    return jsonify(result.data), result.status_code


@app.route("/api/schedules/<utility_id>", methods=["GET"])
def api_schedules_by_utility_id(utility_id: str) -> Tuple[Dict[str, Any], int]:
    result = rate_acuity_service.get_schedules_by_utility_id(utility_id)
    if result.error:
        return jsonify({"error": result.error}), result.status_code
    return jsonify(result.data), result.status_code


@app.route("/api/schedule/details/<schedule_id>", methods=["GET"])
def api_schedule_details(schedule_id: str) -> Tuple[Dict[str, Any], int]:
    result = rate_acuity_service.get_schedule_details(schedule_id)
    if result.error:
        return jsonify({"error": result.error}), result.status_code
    return jsonify({"details": result.data}), result.status_code


@app.errorhandler(404)
def handle_404(error: Any) -> Tuple[Dict[str, Any], int]:
    if request.path.startswith("/api/"):
        return jsonify({"error": "API 路径不存在。"}), 404
    return render_template("404.html"), 404


if __name__ == "__main__":
    # 确保 data 目录以及子目录存在，以便缓存能够写入
    os.makedirs(SCHEDULE_CACHE_DIR, exist_ok=True)
    os.makedirs(DETAIL_CACHE_DIR, exist_ok=True)
    logger.info("Flask 应用启动中...")
    app.run(debug=True)