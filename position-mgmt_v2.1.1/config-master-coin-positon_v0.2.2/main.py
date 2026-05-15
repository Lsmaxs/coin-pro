# -*- coding: utf-8 -*-
"""
回测网页版 | 邢不行 | 2025分享会
author: 邢不行
微信: xbx6660
"""
import json
import mimetypes
import re
import shutil
import sys
import traceback
import zipfile
from datetime import datetime
from functools import wraps
from pathlib import Path

from fastapi import FastAPI, Query, HTTPException, UploadFile, File
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from config import fuel_data_path
from fuel.api_client import client as base_data_api
from model.model import ResponseModel, ToolConfigModel
from service import coin_compare_service
from service.config_service import config_service
from service.data_service import (
    download_daily_and_preprocess_data,
    download_full_and_preprocess_data,
)
from utils.constant import product_list, is_debug
from utils.factor_hub import FactorHub
from utils.log_kit import get_logger
from utils.path_kit import (
    get_folder_path,
    get_file_path,
    get_backtest_file_path,
    get_backtest_folder_path,
    find_config_path,
    get_cfg_root_path,
    migrate_legacy_configs,
)

# 初始化日志记录器
logger = get_logger()

# 迁移遗留配置：将 data/ 下的 .py 配置文件归集到 data/cfg/
migrate_legacy_configs()

# 创建 FastAPI 应用实例
app = FastAPI()

# 挂载静态文件目录，前端静态资源可通过 /static 访问
app.mount("/static", StaticFiles(directory=get_folder_path("static")), name="static")
app.mount(
    "/analysis",
    StaticFiles(directory=get_backtest_folder_path("data", "分析结果")),
    name="analysis",
)

# 主页路由，返回 index.html 或 API 状态信息
@app.get("/", response_class=HTMLResponse)
def index():
    """前端 SPA 主页，优先返回 index.html"""
    index_file = get_file_path("static", "index.html")
    if index_file.exists():
        with open(index_file, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return JSONResponse(
        content={
            "message": "FastAPI Server is running",
            "status": "ok",
            "service": "backtest-qronos",
        }
    )


# 获取指定配置文件内容
@app.get("/qronos/config")
def get_config(config_name: str = Query("config")):
    """获取指定配置文件内容，支持 config_name 参数"""
    logger.info("收到配置数据请求")
    try:
        config_data = config_service.get_config_data(config_name)
        logger.ok(f"配置数据返回成功，包含 {len(config_data)} 个变量")
        return ResponseModel.ok(data=config_data)
    except Exception as e:
        error_msg = f"API请求处理失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


# 获取所有配置文件列表
@app.get("/qronos/configs")
def get_configs():
    """获取 data 目录下所有配置文件列表"""
    logger.info("收到获取配置列表请求")
    try:
        configs = config_service.get_config_list()
        logger.ok(f"配置列表获取成功，共 {len(configs)} 个配置")
        return ResponseModel.ok(data={"configs": configs, "total": len(configs)})
    except Exception as e:
        msg = f"配置列表获取失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


# 新建/保存配置文件
@app.post("/qronos/config")
def create_config(data: dict, group_name: str = Query(None)):
    """保存配置文件，body 需包含 name 字段"""
    logger.info("收到创建配置文件请求")
    try:
        if not data or "name" not in data or not data["name"]:
            return ResponseModel.error(msg="缺少必填字段: name")
        config = config_service.create_config_from_request(data)
        result = config_service.save_config_file(config, group=group_name)
        return ResponseModel.ok(data=result, msg="配置文件创建成功")
    except ValueError as e:
        logger.error(f"配置数据验证失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=str(e))
    except Exception as e:
        error_msg = f"创建配置失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


# 删除指定配置文件
@app.delete("/qronos/config")
def delete_config(config_name: str = Query("config")):
    """删除指定的配置文件"""
    try:
        logger.info(f"收到删除配置文件请求: {config_name}")
        if config_name == "config":
            return ResponseModel.error(msg="无法删除当前策略 config.py ")

        # 通过名字定位文件路径
        file_path = find_config_path(config_name)

        # 检查文件是否存在
        if not file_path or not file_path.exists():
            logger.warning(f"删除的文件不存在: {config_name}")
        else:
            # 删除文件
            file_path.unlink(missing_ok=True)
            logger.ok(f"配置文件删除成功: {config_name}.py")

        return ResponseModel.ok(msg="配置文件删除成功")

    except Exception as e:
        msg = f"删除配置文件失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.post("/qronos/config/copy")
def copy_config(
    raw_name: str = Query("config"), target_name: str = Query("config_copy")
):
    """复制配置文件并修改backtest_name"""
    try:
        logger.info(f"收到原文件名称: {raw_name}，目标文件名称: {target_name}")
        if target_name == "config":
            return ResponseModel.error(msg="无法将策略保存为 config.py")

        raw_file_path = find_config_path(raw_name)
        if not raw_file_path or not raw_file_path.exists():
            return ResponseModel.error(msg=f"未找到需要复制的配置 {raw_name}")

        # 确定目标路径：与源文件同分组
        cfg_root = get_cfg_root_path(as_path_type=True)
        if cfg_root in raw_file_path.parents:
            # 源文件在 cfg 目录下，目标放入同一分组
            target_dir = raw_file_path.parent
        else:
            # 源文件是 active config.py（不在 cfg 下），目标放入 cfg 根目录
            target_dir = cfg_root
        target_file_path = target_dir / f"{target_name}.py"

        # 读取源文件内容
        with open(raw_file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # 调用 service 层共享 helper 同步 backtest_name
        modified_content, matched = config_service.replace_backtest_name(content, target_name)
        if not matched:
            return ResponseModel.error(
                msg=f"原配置文件配置项不全，请修改 {raw_name} 配置"
            )
        logger.info(f"已修改backtest_name为: {target_name}")

        # 写入目标文件
        target_dir.mkdir(parents=True, exist_ok=True)
        with open(target_file_path, "w", encoding="utf-8") as f:
            f.write(modified_content)

        logger.ok(f"配置文件复制成功: {raw_name}.py -> {target_name}.py")
        return ResponseModel.ok(
            msg=f"配置文件复制成功，已修改backtest_name为: {target_name}"
        )

    except Exception as e:
        msg = f"文件复制失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.put("/qronos/config/rename")
def rename_config(
    raw_name: str = Query(..., description="原配置名，不含 .py"),
    target_name: str = Query(..., description="新配置名，不含 .py"),
):
    """重命名配置文件并同步 backtest_name。

    约束：
    - 同目录内不重复（跨分组同名允许）
    - 保留名 'config' 双向禁用
    - 源文件必须已有 backtest_name 赋值行
    """
    try:
        logger.info(f"收到重命名请求: {raw_name} -> {target_name}")
        result = config_service.rename_config_file(raw_name, target_name)
        return ResponseModel.ok(
            data=result,
            msg=f"配置文件重命名成功，已同步 backtest_name: {target_name}",
        )
    except (ValueError, FileNotFoundError, FileExistsError) as e:
        logger.error(f"重命名失败: {e}")
        return ResponseModel.error(msg=str(e))
    except Exception as e:
        msg = f"重命名失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.post("/qronos/config/apply")
def apply_config(config_name: str = Query("config")):
    logger.info(f"应用配置的名称: {config_name}")
    if config_name == "config":
        logger.warning(f"config 配置不需要再次应用")
        return ResponseModel.ok()

    raw_config_path = find_config_path(config_name)
    if not raw_config_path or not raw_config_path.exists():
        return ResponseModel.error(msg=f"应用的配置文件路径不存在: {config_name} ")

    # 拷贝这个配置到回测框架根目录下，并重命名为 config.py，直接覆盖掉
    if is_debug:
        target_config_path = get_file_path("data", "config.py")
    else:
        target_config_path = get_backtest_file_path("config.py")
    shutil.copy2(raw_config_path, target_config_path)
    # 删除源文件
    raw_config_path.unlink(missing_ok=True)
    # 删除 tools 配置
    tools_config_path = get_backtest_folder_path("data", "tools_config")
    if tools_config_path.exists():
        shutil.rmtree(tools_config_path)
    logger.info(f"应用新的策略配置，自动删除回测框架下 data/tools_config 配置")

    return ResponseModel.ok()


@app.post("/qronos/config/import")
def import_config(file: UploadFile = File(...)):
    """导入策略配置文件，支持zip格式"""
    try:
        logger.info(f"收到导入配置文件请求: {file.filename}")

        # 检查文件格式
        if not file.filename.endswith(".zip"):
            return ResponseModel.error(msg="只支持.zip格式文件")

        # 使用data/temp目录
        temp_dir = get_folder_path("data", "temp", "config")
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_path = Path(temp_dir)
        zip_path = temp_path / file.filename

        # 保存上传的文件
        with open(zip_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 解压文件
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            zip_ref.extractall(temp_path)

        # 遍历解压后的目录结构
        copied_files = []
        config_files_to_convert = []

        # 处理 stg_intro_pos.json 文件
        # 本地的 stg_intro_pos.json
        stg_intro_path = get_file_path("data", "stg_intro_pos.json")
        if stg_intro_path.exists():
            with open(stg_intro_path, "r", encoding="utf-8") as f:
                local_intro = json.load(f)
        else:
            local_intro = []
        # 导入的 stg_intro_pos.json
        import_intro_path = temp_path / "stg_intro_pos.json"
        if import_intro_path.exists():
            with open(import_intro_path, "r", encoding="utf-8") as f:
                import_intro = json.load(f)
        else:
            import_intro = []
        # 扩充数据
        local_intro.extend(import_intro)
        # 去重
        seen = set()
        unique_list = []
        for item in local_intro:
            if item["name"] not in seen:
                seen.add(item["name"])
                unique_list.append(item)
        with open(stg_intro_path, "w", encoding="utf-8") as f:
            json.dump(unique_list, f, ensure_ascii=False, indent=2)

        # 处理 py 文件
        for item in temp_path.rglob("*.py"):
            if item.is_file():
                # 获取相对路径
                relative_path = item.relative_to(temp_path)
                target_dir = None

                # 根据目录名确定目标目录
                if str(relative_path.parent) in ["factors", "factor"]:
                    if is_debug:
                        target_dir = get_folder_path("data", "factors")
                    else:
                        target_dir = get_backtest_folder_path("factors")
                elif str(relative_path.parent) in ["sections", "section"]:
                    if is_debug:
                        target_dir = get_folder_path("data", "sections")
                    else:
                        target_dir = get_backtest_folder_path("sections")
                elif str(relative_path.parent) in ["positions", "position"]:
                    if is_debug:
                        target_dir = get_folder_path("data", "positions")
                    else:
                        target_dir = get_backtest_folder_path("positions")
                elif str(relative_path.parent) in ["signals", "signal"]:
                    if is_debug:
                        target_dir = get_folder_path("data", "signals")
                    else:
                        target_dir = get_backtest_folder_path("signals")
                else:
                    # 选币框架，根目录下是 config
                    # 仓管框架，accounts 目录下是 config
                    # 其他目录的文件，默认放到 data/cfg 目录
                    target_dir = get_cfg_root_path()

                    # 检查是否是实盘配置文件（包含account_config）
                    if (
                        "accounts" in str(relative_path)
                        or "实盘" in str(relative_path)
                        or "精心" in str(relative_path)
                    ):
                        config_files_to_convert.append((item, target_dir))
                        continue

                # 确保目标目录存在
                target_dir.mkdir(parents=True, exist_ok=True)

                # 拷贝文件
                target_file = target_dir / item.name
                shutil.copy2(item, target_file)
                copied_files.append(str(relative_path))
                logger.info(f"已拷贝文件: {item.name} -> {target_file}")

        # 处理需要转换的配置文件
        for config_file, target_dir in config_files_to_convert:
            try:
                converted_filename = (
                    config_service.convert_real_trading_to_backtest_config(config_file)
                )
                if converted_filename:
                    copied_files.append(f"{converted_filename}")
                    logger.info(
                        f"已转换配置文件: {config_file} -> {target_dir}/{converted_filename}"
                    )
                else:
                    # 转换失败时，直接拷贝原文件
                    target_file = target_dir / config_file.name
                    shutil.copy2(config_file, target_file)
                    copied_files.append(config_file.name)
                    logger.warning(
                        f"配置文件转换失败，已拷贝原文件: {config_file.name}"
                    )
            except ValueError as ve:
                # 处理重名等业务逻辑错误
                logger.error(f"配置文件业务逻辑验证失败 {config_file.name}: {ve}")
                # 清理临时文件
                if temp_path.exists():
                    shutil.rmtree(temp_path, ignore_errors=True)
                return ResponseModel.error(msg=f"导入失败: {str(ve)}")
            except Exception as e:
                logger.warning(f"配置文件转换失败 {config_file.name}: {e}")
                # 转换失败时，直接拷贝原文件
                target_file = target_dir / config_file.name
                shutil.copy2(config_file, target_file)
                copied_files.append(config_file.name)

        # 清理临时文件
        if temp_path.exists():
            shutil.rmtree(temp_path, ignore_errors=True)

        logger.ok(f"导入完成，共拷贝 {len(copied_files)} 个文件")
        return ResponseModel.ok(
            data={"imported_files": copied_files, "total_files": len(copied_files)},
            msg="策略导入成功",
        )

    except zipfile.BadZipFile:
        logger.error("上传的文件不是有效的zip格式")
        return ResponseModel.error(msg="上传的文件不是有效的zip格式")
    except Exception as e:
        msg = f"导入配置文件失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.post("/qronos/config/export")
def export_config(config_name: str = Query("config"), is_real: bool = Query(False)):
    """导出指定配置的策略包，包含factors、sections和config文件"""
    try:
        logger.info(f"收到导出配置文件请求: {config_name}, is_real={is_real}")

        # 检查配置文件是否存在
        config_file_path = find_config_path(config_name)
        if not config_file_path or not config_file_path.exists():
            return ResponseModel.error(msg=f"配置文件 {config_name}.py 不存在")

        # 当is_real启用时，对特定策略做导出适配
        adapted_config_data = None
        if is_real:
            config_data = config_service.get_config_data(config_name)
            adapted_config_data = config_service.adapt_drift_exposure_strategy(config_data)

        # 创建临时导出目录
        export_dir = get_folder_path("data", "temp", "export")
        export_dir.mkdir(parents=True, exist_ok=True)

        # 创建zip文件
        zip_filename = f"{config_name}_strategy_{datetime.now().strftime('%Y%m%d%H%M')}.zip"
        zip_path = get_folder_path("data", "temp") / zip_filename

        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            # 将回测配置转换为实盘配置并添加到zip文件中
            real_trading_config_path = config_service.convert_backtest_to_real_trading_config(config_name, config_data=adapted_config_data)
            if real_trading_config_path:
                config_relative_path = f"accounts/config_{config_name}.py"
                zipf.write(real_trading_config_path, config_relative_path)
                logger.info(f"已添加实盘配置文件: {config_relative_path}")
            else:
                logger.error("实盘配置转换失败，使用原始回测配置")
                config_relative_path = f"data/{config_name}.py"
                zipf.write(config_file_path, config_relative_path)
                logger.info(f"已添加回测配置文件: {config_relative_path}")

            for dir_name in ["factors", "sections", "positions", "signals"]:
                factors_dir = (
                    get_backtest_folder_path(dir_name)
                    if not is_debug
                    else get_folder_path("data", dir_name)
                )
                if factors_dir.exists():
                    for factor_file in factors_dir.glob("*.py"):
                        if factor_file.is_file():
                            relative_path = f"{dir_name}/{factor_file.name}"
                            zipf.write(factor_file, relative_path)
                            logger.info(f"已添加文件: {relative_path}")

        # 检查zip文件是否创建成功
        if not zip_path.exists():
            return ResponseModel.error(msg="导出文件创建失败")

        logger.ok(f"导出完成: {zip_filename}")

        return ResponseModel.ok(
            data={"filename": zip_filename, "file_size": zip_path.stat().st_size},
            msg="策略导出成功",
        )

    except Exception as e:
        msg = f"导出配置文件失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.get("/qronos/config/download")
def download_file(filename: str):
    """下载导出的zip文件"""
    try:
        file_path = get_folder_path("data", "temp") / filename

        if not file_path.exists():
            raise HTTPException(status_code=404, detail="文件不存在")

        return FileResponse(
            path=file_path, filename=filename, media_type="application/zip"
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"文件下载失败: {e}")
        raise HTTPException(status_code=500, detail="文件下载失败")


@app.get("/qronos/config/group")
def get_config_group():
    """获取配置分组信息"""
    try:
        groups = []
        cfg_root_path = get_cfg_root_path()
        for f in cfg_root_path.iterdir():
            if f.is_dir() and f.name != "__pycache__":
                groups.append(f.name)

        return ResponseModel.ok(data=groups)
    except Exception as e:
        logger.error(f"获取配置分组信息: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=str(e))


@app.delete("/qronos/config/group")
def delete_config_group(group_name: str = Query("group")):
    """删除配置分组信息"""
    try:
        group_name = group_name.strip()
        cfg_root_path = get_cfg_root_path()
        shutil.rmtree(cfg_root_path / group_name, ignore_errors=True)

        return ResponseModel.ok()
    except Exception as e:
        logger.error(f"删除配置分组信息: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=str(e))


@app.post("/qronos/config/group")
def create_config_group(group_name: str = Query("group")):
    """创建配置分组"""
    try:
        group_name = group_name.strip()

        groups = []
        cfg_root_path = get_cfg_root_path()
        for f in cfg_root_path.iterdir():
            if f.is_dir() and f.name != "__pycache__":
                groups.append(f.name)

        if group_name in groups:
            return ResponseModel.error(msg=f'【{group_name}】名称已存在')

        (cfg_root_path / group_name).mkdir(parents=True, exist_ok=True)
        return ResponseModel.ok()
    except Exception as e:
        logger.error(f"获取配置分组信息: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=str(e))


@app.put("/qronos/config/group/move")
def move_config_group(
    config_name: str = Query(..., description="配置文件名（不含.py后缀）"),
    target_group: str = Query("", description="目标分组名，空字符串表示移到根目录"),
):
    """将配置文件迁移到指定分组"""
    try:
        config_name = config_name.strip()
        target_group = target_group.strip()

        if config_name == "config":
            return ResponseModel.error(msg="无法迁移当前策略 config.py")

        # 定位源文件
        source_path = find_config_path(config_name, as_path_type=True)
        if not source_path or not source_path.exists():
            return ResponseModel.error(msg=f"配置文件不存在: {config_name}")

        # 确定目标目录
        cfg_root = get_cfg_root_path(as_path_type=True)
        target_dir = cfg_root / target_group if target_group else cfg_root
        target_dir.mkdir(parents=True, exist_ok=True)

        # 源和目标同目录，无需移动
        if source_path.parent == target_dir:
            return ResponseModel.ok(msg="配置文件已在目标分组中")

        # 检查目标是否已存在同名文件
        target_path = target_dir / source_path.name
        if target_path.exists():
            return ResponseModel.error(msg=f"目标分组已存在同名配置: {config_name}")

        shutil.move(str(source_path), str(target_path))
        logger.ok(f"配置文件迁移成功: {config_name} -> {target_group or '根目录'}")
        return ResponseModel.ok(msg="配置文件迁移成功")

    except Exception as e:
        msg = f"迁移配置文件失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


# 获取因子文件列表（factors/sections）
@app.get("/qronos/all_factors")
def get_factors():
    """获取因子文件列表，包含 factors 和 sections 目录下的所有 .py 文件"""
    logger.info("获取因子文件列表")

    try:
        results = {}
        for factor_type in ["factors", "sections"]:
            results[factor_type] = []
            if is_debug:
                data_dir = get_folder_path("data", factor_type)
            else:
                data_dir = get_backtest_folder_path(factor_type)

            if data_dir.exists():
                for file in data_dir.iterdir():
                    if (
                        file.is_file()
                        and file.suffix == ".py"
                        and not file.name.startswith("_")
                    ):
                        factor = FactorHub.get_by_name(file.stem, is_debug)
                        info = {
                            k.replace("选币", ""): v for k, v in factor.FA_INTRO.items()
                        }
                        results[factor_type].append({"name": file.stem, "info": info})
            logger.ok(f"找到 {factor_type} {len(results[factor_type])} 个因子文件")

        return ResponseModel.ok(data=results)

    except Exception as e:
        logger.error(f"获取因子列表失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=str(e))


@app.get("/qronos/all_signals")
def get_signals():
    """获取择时因子文件列表，包含 signals 目录下的所有 .py 文件"""
    logger.info("获取择时因子文件列表")

    try:
        results = []
        factor_type = "signals"
        if is_debug:
            data_dir = get_folder_path("data", factor_type)
        else:
            data_dir = get_backtest_folder_path(factor_type)

        if data_dir.exists():
            for file in data_dir.iterdir():
                if (
                    file.is_file()
                    and file.suffix == ".py"
                    and not file.name.startswith("_")
                ):
                    results.append(file.stem)
        logger.ok(f"找到 {factor_type} {len(results)} 个择时因子文件")

        return ResponseModel.ok(data=results)

    except Exception as e:
        logger.error(f"获取择时因子列表失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=str(e))


@app.get("/qronos/all_strategies")
def all_strategies():
    """获取策略文件列表，包含 策略库 目录下的所有 .py 文件"""
    try:
        local_intro_path = get_file_path("data", "stg_intro_pos.json")
        if local_intro_path.exists():
            with open(local_intro_path, "r", encoding="utf-8") as f:
                local_intro = json.load(f)

            strategies = [intro["name"] for intro in local_intro]
            results = {"strategies": strategies}

            logger.ok(f"找到策略库 {len(strategies)} 个策略文件")
            return ResponseModel.ok(data=results)

        return ResponseModel.ok(msg=f"stg_intro_pos.json文件不存在")
    except Exception as e:
        logger.error(f"获取策略文件列表失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=str(e))


@app.get("/qronos/strategy/info")
def strategy_info(name: str = Query("config")):
    """获取策略详细信息，读取策略文件中的 STG_INTRO 变量"""
    try:
        local_intro_path = get_file_path("data", "stg_intro_pos.json")
        if local_intro_path.exists():
            with open(local_intro_path, "r", encoding="utf-8") as f:
                local_intro = json.load(f)
            for stg_intro in local_intro:
                if stg_intro["name"] == name:
                    return ResponseModel.ok(data=stg_intro.get("info", {}))

            return ResponseModel.ok(msg=f"查询{name}信息不存在")
        return ResponseModel.ok(msg=f"stg_intro_pos.json文件不存在")
    except Exception as e:
        error_msg = f"获取策略信息失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=error_msg)


@app.post("/qronos/run_backtest")
def run_backtest():
    """执行回测脚本"""
    logger.info("开始执行回测")

    try:
        python_exec = sys.executable
        py_file = get_backtest_file_path("backtest.py")

        # 检查回测脚本是否存在
        if not py_file.exists():
            logger.error(f"回测脚本不存在: {py_file}")
            return ResponseModel.error(msg="回测脚本不存在，请先应用配置")

        # 检查配置文件是否存在
        config_file = get_backtest_file_path("config.py")
        if not config_file.exists():
            logger.error(f"配置文件不存在: {config_file}")
            return ResponseModel.error(msg="配置文件不存在，请先应用配置")

        # 执行回测脚本
        config_service.execute_backtest_script(python_exec, py_file)

        logger.ok("回测任务完成")
        return ResponseModel.ok()

    except Exception as e:
        logger.error(f"启动回测失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=f"启动回测失败: {str(e)}")


@app.get("/qronos/data/info")
def get_info():
    product_info_path = get_file_path(fuel_data_path, f"product_info.json")
    if product_info_path.exists():
        product_info_dict = json.loads(product_info_path.read_text(encoding="utf-8"))
    else:
        product_info_dict = {}
    return ResponseModel.ok(data=product_info_dict)


@app.post("/qronos/data/fetch_full")
def get_data_fetch_full():
    product_url_dict = {}
    for product_name in product_list:
        res = base_data_api.get_hist_download_link(product_name)
        if res.status_code == 200:
            data = res.json()["data"]
            if data and ("url" in data):
                product_url_dict[product_name] = data["url"]
            else:
                logger.error(f"获取下载链接失败: {data}")
        else:
            logger.error(f"获取下载链接失败 {res.status_code}")

    # 下载
    download_full_and_preprocess_data(product_url_dict)

    return ResponseModel.ok(data=list(product_url_dict.keys()))


@app.post("/qronos/data/fetch_daily")
def get_data_fetch_daily():
    # 下载
    download_daily_and_preprocess_data()
    return ResponseModel.ok(msg="调用增量更新成功")


@app.get("/qronos/param_search/list")
def param_search_list():
    """获取参数搜索配置列表，读取 data/param_search 目录下的所有 json 文件"""
    logger.info("收到获取参数搜索配置列表请求")
    try:
        param_search_dir = get_folder_path("data", "param_search")
        param_search_dir.mkdir(parents=True, exist_ok=True)

        configs = []
        if param_search_dir.exists():
            for file_path in param_search_dir.glob("*.json"):
                if file_path.is_file():
                    try:
                        with open(file_path, "r", encoding="utf-8") as f:
                            configs.append(file_path.stem)
                    except (json.JSONDecodeError, Exception) as e:
                        logger.warning(
                            f"读取参数搜索配置文件失败: {file_path.name}, 错误: {e}"
                        )
                        continue

        logger.ok(f"参数搜索配置列表获取成功，共 {len(configs)} 个配置")
        return ResponseModel.ok(data={"configs": configs, "total": len(configs)})

    except Exception as e:
        msg = f"获取参数搜索配置列表失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


# 获取单个参数搜索配置详情
@app.get("/qronos/param_search")
def get_param_search(name: str = Query(..., description="参数搜索配置名称")):
    """获取指定参数搜索配置文件内容"""
    logger.info(f"收到获取参数搜索配置请求: {name}")
    try:
        param_search_dir = get_folder_path("data", "param_search")
        config_file = param_search_dir / f"{name}.json"

        if not config_file.exists():
            return ResponseModel.error(msg=f"参数搜索配置文件不存在: {name}.json")

        with open(config_file, "r", encoding="utf-8") as f:
            config_data = json.load(f)

        logger.ok(f"参数搜索配置获取成功: {name}")
        return ResponseModel.ok(data=config_data)

    except json.JSONDecodeError as e:
        error_msg = f"参数搜索配置文件格式错误: {str(e)}"
        logger.error(error_msg)
        return ResponseModel.error(msg=error_msg)
    except Exception as e:
        error_msg = f"获取参数搜索配置失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=error_msg)


# 创建/保存参数搜索配置
@app.post("/qronos/param_search")
def create_param_search(data: dict):
    """创建参数搜索配置，body 需包含 name 字段"""
    logger.info("收到创建参数搜索配置请求")
    try:
        if not data or not data.get("name", None):
            return ResponseModel.error(msg="缺少必填字段: name")

        config_name = data["name"]
        # 处理search_name逻辑：如果未提供，默认与name保持一致
        data["search_name"] = (
            data["search_name"] if data["search_name"] else config_name
        )

        path_list = [get_file_path("data", "param_search", f"{config_name}.json")]
        if data["name"] == "config" and not is_debug:
            path_list.append(get_backtest_file_path("config.json"))
        for config_file in path_list:
            config_file.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        logger.ok(f"参数搜索配置创建成功: {config_name}.json")
        return ResponseModel.ok(
            data={"filename": f"{config_name}.json"}, msg="参数搜索配置创建成功"
        )

    except Exception as e:
        error_msg = f"创建参数搜索配置失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


# 删除参数搜索配置
@app.delete("/qronos/param_search")
def delete_param_search(name: str = Query(..., description="参数搜索配置名称")):
    """删除指定的参数搜索配置文件"""
    try:
        logger.info(f"收到删除参数搜索配置请求: {name}")

        # 限制删除当前配置
        if name == "config":
            return ResponseModel.error(msg="无法删除当前参数搜索配置 config.json")

        param_search_dir = get_folder_path("data", "param_search")
        config_file = param_search_dir / f"{name}.json"

        # 检查文件是否存在
        if not config_file.exists():
            logger.warning(f"删除的参数搜索配置文件不存在: {config_file}")
        else:
            # 删除文件
            config_file.unlink(missing_ok=True)
            logger.ok(f"参数搜索配置删除成功: {name}.json")

        return ResponseModel.ok(msg="参数搜索配置删除成功")

    except Exception as e:
        msg = f"删除参数搜索配置失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.post("/qronos/param_search/copy")
def copy_param_search(
    raw_name: str = Query("config"), target_name: str = Query("config_copy")
):
    """复制参数搜索配置并修改name"""
    try:
        logger.info(
            f"收到复制参数搜索配置请求 - 原文件名: {raw_name}，目标文件名: {target_name}"
        )

        # 限制复制为config
        if target_name == "config":
            return ResponseModel.error(msg="无法将参数搜索配置保存为 config.json")

        if raw_name == "config" and not is_debug:
            raw_file_path = get_backtest_file_path("config.json")
        else:
            raw_file_path = get_file_path("data", "param_search", f"{raw_name}.json")
        target_file_path = get_file_path("data", "param_search", f"{target_name}.json")
        if not raw_file_path.exists():
            return ResponseModel.ok()

        # 读取源文件内容
        with open(raw_file_path, "r", encoding="utf-8") as f:
            config_data = json.load(f)

        # 修改name字段
        config_data["name"] = target_name
        config_data["search_name"] = target_name

        # 写入目标文件
        with open(target_file_path, "w", encoding="utf-8") as f:
            json.dump(config_data, f, ensure_ascii=False, indent=2)

        logger.ok(f"参数搜索配置复制成功: {raw_name}.json -> {target_name}.json")
        return ResponseModel.ok(
            msg=f"参数搜索配置复制成功，已修改name为: {target_name}"
        )

    except json.JSONDecodeError as e:
        msg = f"参数搜索配置文件格式错误: {e}"
        logger.error(msg)
        return ResponseModel.error(msg=msg)
    except Exception as e:
        msg = f"复制参数搜索配置失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.post("/qronos/param_search/apply")
def apply_param_search(name: str = Query("config")):
    """应用参数搜索配置，将指定配置复制为config.json"""
    try:
        logger.info(f"应用参数搜索配置: {name}")

        # config配置不需要再次应用
        if name == "config":
            logger.warning(f"config 参数搜索配置不需要再次应用")
            return ResponseModel.ok(msg="当前配置已是活跃状态")

        param_search_dir = get_folder_path("data", "param_search")
        raw_config_path = param_search_dir / f"{name}.json"

        if not raw_config_path.exists():
            return ResponseModel.error(msg=f"应用的参数搜索配置不存在: {name}.json")

        # 读取源配置
        with open(raw_config_path, "r", encoding="utf-8") as f:
            config_data = json.load(f)

        # 修改为config配置
        config_data["name"] = "config"

        # 复制为config.json
        # 拷贝这个配置到回测框架根目录下，并重命名为 config.py，直接覆盖掉
        path_list = [param_search_dir / "config.json"]
        if not is_debug:
            path_list.append(get_backtest_file_path("config.json"))
        for _tart_confi_path in path_list:
            with open(_tart_confi_path, "w", encoding="utf-8") as f:
                json.dump(config_data, f, ensure_ascii=False, indent=2)

        # 删除源文件
        raw_config_path.unlink(missing_ok=True)
        # 删除 tools 配置
        tools_config_path = get_backtest_folder_path("data", "tools_config")
        if tools_config_path.exists():
            shutil.rmtree(tools_config_path)
        logger.info(f"应用新的策略配置，自动删除回测框架下 data/tools_config 配置")

        logger.ok(f"参数搜索配置应用成功: {name}.json -> config.json")
        return ResponseModel.ok(msg="参数搜索配置应用成功")

    except json.JSONDecodeError as e:
        msg = f"参数搜索配置文件格式错误: {e}"
        logger.error(msg)
        return ResponseModel.error(msg=msg)
    except Exception as e:
        msg = f"应用参数搜索配置失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.post("/qronos/run_param_search")
def run_backtest():
    """执行遍历脚本"""
    logger.info("开始执行遍历")

    try:
        python_exec = sys.executable
        py_file = get_backtest_file_path("param_search_beta_for_ui.py")

        # 检查回测脚本是否存在
        if not py_file.exists():
            logger.error(f"遍历脚本不存在: {py_file}")
            return ResponseModel.error(
                msg="遍历脚本不存在，请先检查 param_search_beta_for_ui.py"
            )

        # 检查配置文件是否存在
        config_file = get_backtest_file_path("config.json")
        if not config_file.exists():
            logger.error(f"配置文件不存在: {config_file}")
            return ResponseModel.error(msg="配置文件不存在，请先应用配置")

        # 执行回测脚本
        config_service.execute_backtest_script(python_exec, py_file)

        logger.ok("遍历任务完成")
        return ResponseModel.ok()

    except Exception as e:
        logger.error(f"启动遍历失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=f"启动遍历失败: {str(e)}")


@app.get("/qronos/tools")
def get_tools():
    """获取工具文件列表"""
    logger.info("收到获取工具文件列表请求")

    try:
        tools_dir = get_backtest_folder_path("tools")
        tools_names = []

        if tools_dir.exists():
            for file in tools_dir.iterdir():
                if (
                    file.is_file()
                    and file.suffix == ".py"
                    and not file.name.startswith("_")
                    and file.name.startswith("tool")
                ):
                    tools_names.append(file.stem)
        tools_names = sorted(tools_names)
        logger.ok(f"找到 {len(tools_names)} 个工具文件")
        return ResponseModel.ok(data=tools_names)

    except Exception as e:
        error_msg = f"获取工具文件列表失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.get("/qronos/tools/cache_factor")
def get_cache_factor():
    """获取缓存因子文件列表"""
    logger.info("收到缓存因子文件列表请求")

    try:
        config_data = config_service.get_config_data("config")

        cache_factor_dir = get_backtest_folder_path(
            "data", "运行缓存", config_data.get("backtest_name")
        )

        factors = []

        if cache_factor_dir.exists():
            for file in cache_factor_dir.iterdir():
                if (
                    file.is_file()
                    and file.suffix == ".pkl"
                    and file.name.startswith("factor_")
                ):
                    factors.append(file.stem)

        logger.ok(f"找到 {len(factors)} 个缓存因子文件")
        return ResponseModel.ok(data=factors)

    except Exception as e:
        error_msg = f"获取缓存因子文件列表失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.get("/qronos/tools/backtest_result")
def get_backtest_result():
    """获取回测结果目录列表"""
    logger.info("收到获取回测结果目录列表请求")

    try:
        backtest_result_dir = get_backtest_folder_path("data", "回测结果")

        results = []
        if backtest_result_dir.exists():
            for file in backtest_result_dir.iterdir():
                if file.is_dir():
                    results.append(file.stem)

        logger.ok(f"找到 {len(results)} 个回测结果目录")
        return ResponseModel.ok(data=results)

    except Exception as e:
        error_msg = f"获取回测结果目录列表失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.post("/qronos/tools/import")
def import_tools(file: UploadFile = File(...)):
    """导入三方工具文件，支持py格式"""
    temp_dir = None
    target_file = None

    try:
        logger.info(f"收到导入工具文件请求: {file.filename}")

        # 1. 检查文件格式
        if not file.filename.endswith(".py"):
            return ResponseModel.error(msg="只支持.py格式文件")

        # 2. 创建临时目录
        temp_dir = get_folder_path("data", "temp", "import_tools")
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_file_path = temp_dir / file.filename

        # 3. 保存上传的文件到临时目录
        with open(temp_file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        logger.info(f"文件已保存到临时目录: {temp_file_path}")

        # 4. 读取文件内容并检查是否引用 rainbow_sdk
        with open(temp_file_path, "r", encoding="utf-8") as f:
            file_content = f.read()

        if "rainbow_sdk" not in file_content:
            # 清理临时目录
            if temp_dir and temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
            logger.warning(f"文件未使用 rainbow_sdk: {file.filename}")
            return ResponseModel.error(msg="该工具文件没有使用 rainbow_sdk，禁止导入")

        logger.info("检测到文件使用了 rainbow_sdk")

        # 5. 复制文件到目标目录
        target_folder = get_backtest_folder_path("tools")
        target_folder.mkdir(parents=True, exist_ok=True)
        target_file = target_folder / file.filename
        shutil.copy2(temp_file_path, target_file)

        logger.info(f"文件已复制到目标目录: {target_file}")

        # 6. 设置环境变量并执行脚本
        python_exec = sys.executable
        custom_env = {"RAINBOW_SDK_IMPORT_TOOL": "True"}

        logger.info("开始执行工具脚本以生成配置")
        config_service.execute_backtest_script(python_exec, target_file, env=custom_env)

        logger.ok(f"工具导入成功: {file.filename}")

        # 7. 清理临时目录
        if temp_dir and temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
        logger.info("临时目录已清理")

        return ResponseModel.ok(
            data={"filename": file.filename},
            msg="三方工具导入成功",
        )

    except Exception as e:
        # 回滚：删除已复制的文件
        if target_file and target_file.exists():
            try:
                target_file.unlink(missing_ok=True)
                logger.info(f"已回滚删除目标文件: {target_file}")
            except Exception as rollback_error:
                logger.error(f"回滚删除文件失败: {rollback_error}")

        # 清理临时目录
        if temp_dir and temp_dir.exists():
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
                logger.info("临时目录已清理")
            except Exception as cleanup_error:
                logger.error(f"清理临时目录失败: {cleanup_error}")

        msg = f"导入三方工具失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=msg)


@app.post("/qronos/tools/input")
def save_tools_input(name: str, tool_config: dict):
    """保存工具输入文件"""
    logger.info("收到保存工具输入请求")

    try:
        if not name:
            return ResponseModel.error(msg="缺少必填字段: name")

        config_name = name.strip()

        file_path = get_backtest_file_path(
            "data", "tools_config", f"{config_name}_input.json"
        )

        # 保存配置文件
        file_path.write_text(
            json.dumps(tool_config, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        logger.ok(f"工具输入保存成功: {config_name}.json")
        return ResponseModel.ok(msg="配置保存成功")

    except Exception as e:
        error_msg = f"保存工具输入失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.get("/qronos/tools/input")
def get_tools_input(name: str):
    logger.info("收到获取工具输入请求")

    try:
        if not name:
            return ResponseModel.error(msg="缺少必填字段: name")

        config_name = name.strip()

        file_path = get_backtest_file_path(
            "data", "tools_config", f"{config_name}_input.json"
        )

        if not file_path.exists():
            logger.warning(f"工具输入文件不存在: {config_name}.json")
            return ResponseModel.ok()

        # 保存配置文件
        with open(file_path, "r", encoding="utf-8") as f:
            tool_config = json.load(f)

        logger.ok(f"工具配置输入成功: {config_name}.json")
        return ResponseModel.ok(data=tool_config)

    except Exception as e:
        error_msg = f"获取工具输入失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.get("/qronos/tools/cfg")
def get_tools_cfg(name: str):
    logger.info("收到获取工具配置请求")

    try:
        if not name:
            return ResponseModel.error(msg="缺少必填字段: name")

        config_name = name.strip()

        file_path = get_backtest_file_path(
            "data", "tools_config", f"{config_name}_config.json"
        )

        if not file_path.exists():
            logger.warning(f"工具配置文件不存在，该工具可能稍微配置")
            return ResponseModel.ok()

        # 保存配置文件
        with open(file_path, "r", encoding="utf-8") as f:
            tool_config = json.load(f)

        logger.ok(f"工具配置获取成功: {config_name}.json")
        return ResponseModel.ok(data=tool_config)

    except Exception as e:
        error_msg = f"获取工具配置失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.get("/qronos/tools/output")
def get_tools_output(name: str):
    """获取工具输出配置文件"""
    logger.info(f"收到获取工具输出结果请求: {name}")

    try:
        # 参数验证
        if not name or not isinstance(name, str) or not name.strip():
            return ResponseModel.error(msg="配置名称不能为空")

        config_name = name.strip()

        file_path = get_backtest_file_path(
            "data", "tools_config", f"{config_name}_output.json"
        )

        # 检查文件是否存在
        if not file_path.exists():
            logger.warning(f"工具输出文件不存在: {config_name}.json")
            return ResponseModel.ok()

        # 读取配置文件
        with open(file_path, "r", encoding="utf-8") as f:
            output_data = json.load(f)

        for output in output_data:
            output["html"] = f"/analysis/{output['html']}"
        logger.ok(f"工具输出结果获取成功: {config_name}.json")
        return ResponseModel.ok(data=output_data)

    except Exception as e:
        error_msg = f"获取工具数据结果失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.get("/qronos/tools/filter_list")
def get_tool_filter_list():
    """获取指定配置文件内容，支持 config_name 参数"""
    logger.info("收到获取当前配置，分域数据请求")
    try:
        config_data = config_service.get_config_data('config')
        keywords = ['filter_list', 'long_filter_list', 'short_filter_list']

        filter_list = []
        for keyword in keywords:
            for stg in config_data['strategy_list']:
                if keyword in stg:
                    for factor in stg[keyword]:
                        if factor[2] == 'pct:>=-999':
                            filter_list.append(factor)

        logger.ok(f"分域数据返回成功")
        return ResponseModel.ok(data=filter_list)
    except Exception as e:
        error_msg = f"分域数据请求失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.get("/qronos/tools/factor_params")
def get_tool_factor_params():
    """获取指定配置文件内容，支持 config_name 参数"""
    logger.info("收到获取选币参数请求")
    try:
        config_data = config_service.get_config_data('config')
        keywords = ['factor_list', 'long_factor_list', 'short_factor_list']

        factor_params = {}
        for keyword in keywords:
            for stg in config_data['strategy_list']:
                if keyword in stg:
                    for factor in stg[keyword]:
                        if factor[0] in factor_params:
                            factor_params[factor[0]].append(factor[2])
                        else:
                            factor_params[factor[0]] = [factor[2]]

        logger.ok(f"选币参数返回成功")
        return ResponseModel.ok(data=factor_params)
    except Exception as e:
        error_msg = f"选币参数请求失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.post("/qronos/run_tool")
def run_tool(name):
    """执行分析工具脚本"""
    logger.info("开始执行分析工具")

    try:
        python_exec = sys.executable
        py_file = get_backtest_file_path("tools", f"{name}.py")

        # 检查脚本是否存在
        if not py_file.exists():
            logger.error(f"工具脚本不存在: {py_file}")
            return ResponseModel.error(msg=f"工具脚本不存在，请先检查 {py_file}")

        # 执行脚本
        config_service.execute_backtest_script(python_exec, py_file)

        logger.ok("执行分析工具任务完成")
        return ResponseModel.ok()

    except Exception as e:
        logger.error(f"启动分析工具失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.error(msg=f"启动分析工具失败: {str(e)}")


# ==================== 自研模板管理 ====================


def _validate_template_name(name: str) -> str | None:
    """校验模板名称安全性，返回错误信息或 None"""
    if not name or not name.strip():
        return "模板名称不能为空"
    for ch in ['/', '\\', '..']:
        if ch in name:
            return f"模板名称包含非法字符: {ch}"
    return None


@app.get("/qronos/custom_template/list")
def custom_template_list():
    """获取自研模板名称列表"""
    logger.info("收到获取自研模板列表请求")
    try:
        template_dir = get_folder_path("data", "custom_templates")

        templates = []
        for file_path in template_dir.glob("*.json"):
            if file_path.is_file():
                templates.append(file_path.stem)

        logger.ok(f"自研模板列表获取成功，共 {len(templates)} 个模板")
        return ResponseModel.ok(data={"templates": templates, "total": len(templates)})

    except Exception as e:
        msg = f"获取自研模板列表失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=msg)


@app.get("/qronos/custom_template")
def get_custom_template(name: str = Query(..., description="自研模板名称")):
    """根据名称查询自研模板信息"""
    name = name.strip()
    logger.info(f"收到获取自研模板请求: {name}")
    try:
        error = _validate_template_name(name)
        if error:
            return ResponseModel.error(msg=error)

        template_dir = get_folder_path("data", "custom_templates")
        template_file = template_dir / f"{name}.json"

        if not template_file.exists():
            return ResponseModel.error(msg=f"自研模板不存在: {name}")

        with open(template_file, "r", encoding="utf-8") as f:
            template_data = json.load(f)

        logger.ok(f"自研模板获取成功: {name}")
        return ResponseModel.ok(data=template_data)

    except json.JSONDecodeError as e:
        error_msg = f"自研模板文件格式错误: {str(e)}"
        logger.error(error_msg)
        return ResponseModel.error(msg=error_msg)
    except Exception as e:
        error_msg = f"获取自研模板失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.post("/qronos/custom_template")
def save_custom_template(data: dict):
    """保存/更新自研模板，body 需包含 name 字段"""
    logger.info("收到保存自研模板请求")
    try:
        if not data or not data.get("name"):
            return ResponseModel.error(msg="缺少必填字段: name")

        template_name = data["name"].strip()
        data["name"] = template_name
        error = _validate_template_name(template_name)
        if error:
            return ResponseModel.error(msg=error)

        template_file = get_file_path("data", "custom_templates", f"{template_name}.json")
        template_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        logger.ok(f"自研模板保存成功: {template_name}")
        return ResponseModel.ok(
            data={"filename": f"{template_name}.json"}, msg="自研模板保存成功"
        )

    except Exception as e:
        error_msg = f"保存自研模板失败: {str(e)}"
        logger.error(error_msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=error_msg)


@app.delete("/qronos/custom_template")
def delete_custom_template(name: str = Query(..., description="自研模板名称")):
    """删除指定的自研模板"""
    name = name.strip()
    try:
        logger.info(f"收到删除自研模板请求: {name}")

        error = _validate_template_name(name)
        if error:
            return ResponseModel.error(msg=error)

        template_dir = get_folder_path("data", "custom_templates")
        template_file = template_dir / f"{name}.json"

        if not template_file.exists():
            return ResponseModel.error(msg=f"自研模板不存在: {name}")

        template_file.unlink(missing_ok=True)
        logger.ok(f"自研模板删除成功: {name}")

        return ResponseModel.ok(msg="自研模板删除成功")

    except Exception as e:
        msg = f"删除自研模板失败: {e}"
        logger.error(msg)
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=msg)


# =========================================================================
# 选币回测/实盘对比菜单
# 参考设计文档：docs/superpowers/specs/2026-04-08-coin-compare-api-design.md
# =========================================================================


def _handle_read_errors(func):
    """把 FileNotFoundError 翻译成"请先生成"业务错误，其他异常走 fail。"""

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except FileNotFoundError as e:
            logger.warning(f"选币对比数据未生成: {e}")
            return ResponseModel.error(msg="尚未生成对比数据，请先点击生成")
        except ValueError as e:
            logger.warning(f"选币对比读取参数错误: {e}")
            return ResponseModel.error(msg=str(e))
        except Exception as e:
            logger.error(f"选币对比读取失败: {e}")
            logger.error(traceback.format_exc())
            return ResponseModel.fail(msg=str(e))

    return wrapper


@app.get("/qronos/coin_compare/strategies")
def coin_compare_list_strategies():
    """列出所有回测策略及其导入/生成状态。"""
    logger.info("收到选币对比策略列表请求")
    try:
        data = coin_compare_service.list_strategies()
        logger.ok(f"选币对比策略列表返回成功，共 {len(data)} 个")
        return ResponseModel.ok(data=data)
    except Exception as e:
        logger.error(f"选币对比策略列表失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=str(e))


@app.post("/qronos/coin_compare/import")
async def coin_compare_import_zip(
    strategy_name: str = Query(...),
    file: UploadFile = File(...),
):
    """上传 zip 并导入为实盘对比数据。"""
    logger.info(f"收到选币对比导入请求: strategy={strategy_name}, file={file.filename}")
    try:
        zip_bytes = await file.read()
        data = coin_compare_service.import_zip(strategy_name, zip_bytes, filename=file.filename or "")
        logger.ok(f"选币对比数据导入成功: {data}")
        return ResponseModel.ok(data=data, msg="导入成功")
    except ValueError as e:
        logger.warning(f"选币对比导入参数错误: {e}")
        return ResponseModel.error(msg=str(e))
    except Exception as e:
        logger.error(f"选币对比导入失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=str(e))


@app.post("/qronos/coin_compare/generate")
def coin_compare_generate(strategy_name: str = Query(...)):
    """同步触发对比脚本，生成 5 份 JSON。"""
    logger.info(f"收到选币对比生成请求: strategy={strategy_name}")
    try:
        data = coin_compare_service.generate(strategy_name)
        logger.ok(f"选币对比生成成功: {data}")
        return ResponseModel.ok(data=data, msg="生成成功")
    except ValueError as e:
        logger.warning(f"选币对比生成参数错误: {e}")
        return ResponseModel.error(msg=str(e))
    except Exception as e:
        logger.error(f"选币对比生成失败: {e}")
        logger.error(traceback.format_exc())
        return ResponseModel.fail(msg=str(e))


@app.get("/qronos/coin_compare/head")
@_handle_read_errors
def coin_compare_head(strategy_name: str = Query(...)):
    return ResponseModel.ok(data=coin_compare_service.read_head(strategy_name))


@app.get("/qronos/coin_compare/sub_strategies")
@_handle_read_errors
def coin_compare_sub_strategies(strategy_name: str = Query(...)):
    """列出指定策略下所有子策略名字（从 head.json 抽取）。"""
    return ResponseModel.ok(data=coin_compare_service.read_sub_strategies(strategy_name))


@app.get("/qronos/coin_compare/curves")
@_handle_read_errors
def coin_compare_curves(
    strategy_name: str = Query(...),
    sub_strategy_name: str | None = Query(None),
    start_time: str | None = Query(None),
    end_time: str | None = Query(None),
):
    return ResponseModel.ok(
        data=coin_compare_service.read_curves(strategy_name, sub_strategy_name, start_time, end_time)
    )


@app.get("/qronos/coin_compare/ratio")
@_handle_read_errors
def coin_compare_ratio(
    strategy_name: str = Query(...),
    sub_strategy_name: str | None = Query(None),
    start_time: str | None = Query(None),
    end_time: str | None = Query(None),
):
    """仓位比例曲线。只有子策略维度（无总策略 total）。"""
    return ResponseModel.ok(
        data=coin_compare_service.read_ratio(strategy_name, sub_strategy_name, start_time, end_time)
    )


@app.get("/qronos/coin_compare/selection")
@_handle_read_errors
def coin_compare_selection(
    strategy_name: str = Query(...),
    sub_strategy_name: str | None = Query(None),
    start_time: str | None = Query(None),
    end_time: str | None = Query(None),
):
    return ResponseModel.ok(
        data=coin_compare_service.read_selection(strategy_name, sub_strategy_name, start_time, end_time)
    )


@app.get("/qronos/coin_compare/factor")
@_handle_read_errors
def coin_compare_factor(
    strategy_name: str = Query(...),
    sub_strategy_name: str | None = Query(None),
    start_time: str | None = Query(None),
    end_time: str | None = Query(None),
):
    return ResponseModel.ok(
        data=coin_compare_service.read_factor(strategy_name, sub_strategy_name, start_time, end_time)
    )


@app.get("/qronos/coin_compare/hour_pool")
@_handle_read_errors
def coin_compare_hour_pool(
    strategy_name: str = Query(...),
    sub_strategy_name: str | None = Query(None),  # 接受但静默忽略
    start_time: str | None = Query(None),
    end_time: str | None = Query(None),
):
    return ResponseModel.ok(
        data=coin_compare_service.read_hour_pool(strategy_name, sub_strategy_name, start_time, end_time)
    )


@app.get("/{path:path}", response_class=HTMLResponse)
def catch_all(path: str):
    """
    捕获所有路由，用于SPA前端和静态文件兜底。
    优先返回static目录下的文件，否则返回index.html。
    """
    logger.debug(f"捕获路由请求: {path}")
    file_path = get_file_path("static", path)
    if file_path.exists() and file_path.is_file():
        logger.debug(f"返回静态文件: {path}")
        return FileResponse(file_path, media_type=get_media_type_for_file(file_path))
    else:
        index_path = get_file_path("static", "index.html")
        if index_path.exists():
            logger.debug("返回index.html用于前端路由")
            return FileResponse(
                index_path, media_type=get_media_type_for_file(index_path)
            )
        else:
            logger.warning(f"文件未找到: {path}")
            return JSONResponse(
                status_code=404,
                content={"msg": "File not found", "code": 404, "data": None},
            )


def get_media_type_for_file(file_path: Path) -> str:
    """Determine the correct MIME type for a file based on its extension."""
    suffix = file_path.suffix.lower()

    # Explicit mapping for critical file types
    mime_type_map = {
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".css": "text/css",
        ".html": "text/html",
        ".json": "application/json",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".ico": "image/x-icon",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
        ".ttf": "font/ttf",
        ".eot": "application/vnd.ms-fontobject",
    }

    # Check explicit mapping first
    if suffix in mime_type_map:
        return mime_type_map[suffix]

    # Fall back to system MIME type detection
    mime_type, _ = mimetypes.guess_type(str(file_path))
    return mime_type or "application/octet-stream"


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=7777, reload=False)
