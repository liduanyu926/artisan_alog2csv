import streamlit as st
import json
import csv
import ast
import io
import zipfile
import codecs
from datetime import datetime
from typing import List, Dict, Any, Tuple

# ==========================================
# 辅助函数 (保持原有逻辑)
# ==========================================

def decodeLocalStrict(x: Any | None, default: str = '') -> str:
    if x is None:
        return default
    try:
        return codecs.unicode_escape_decode(x)[0]
    except Exception:
        return str(x) if x is not None else default

def format_date_string(date_str: str) -> str:
    if not date_str:
        return ""
    formats = [
        "%Y-%m-%d", "%Y/%m/%d", "%a %b %d %Y"
    ]
    for fmt in formats:
        try:
            d = datetime.strptime(date_str, fmt)
            return d.strftime("%d.%m.%Y")
        except ValueError:
            continue
    return date_str

def format_time_string(time_str: str) -> str:
    if not time_str:
        return ""
    if len(time_str) > 8:
        return time_str[:8]
    return time_str

def eventtime2string(time: float) -> str:
    if time == 0.0:
        return ''
    di, mo = divmod(time, 60)
    return f'{di:02.0f}:{mo:02.0f}'

def findTPint(timeindex: List[int], timex: List[float], temp: List[float]) -> int:
    TP: float = 1000.0
    idx: int = 0
    start: int = 0
    end: int = len(timex)
    
    EOR_index = end
    if len(timeindex) > 6 and timeindex[6]:
        EOR_index = timeindex[6]
    if start < EOR_index < end:
        end = EOR_index
        
    FCs_index = end
    if len(timeindex) > 2 and timeindex[2]:
        FCs_index = timeindex[2]
    if start < FCs_index < end:
        end = FCs_index
        
    SOR_index = start
    if len(timeindex) > 0 and timeindex[0] != -1:
        SOR_index = timeindex[0]
    if start < SOR_index < end:
        start = SOR_index
        
    for i in range(end - 1, start - 1, -1):
        if i < len(temp):
            if temp[i] > 0 and temp[i] < TP:
                TP = temp[i]
                idx = i
    return idx

# ==========================================
# 核心转换逻辑 (适配内存操作)
# ==========================================

def process_profile_data(profile: Dict[str, Any]) -> str | None:
    """
    处理单个 profile 数据并返回 CSV 字符串。
    如果数据无效，返回 None。
    """
    required_keys = ['mode', 'timex', 'timeindex', 'temp1', 'temp2', 'roastdate', 'roasttime']
    
    if not (all(key in profile for key in required_keys) and len(profile['timex']) > 0):
        return None

    timeindex = profile['timeindex']
    timex = profile['timex']
    temp1 = profile['temp1']
    temp2 = profile['temp2']
    extratimex_val = profile.get('extratimex', [])
    extradevices: int = len(extratimex_val) if extratimex_val else 0

    start_time_offset = timex[0] if timex else 0
    timex_zero = [tx - start_time_offset for tx in timex]
    
    def get_idx_time(idx):
        if idx < len(timeindex) and timeindex[idx] > -1 and timeindex[idx] < len(timex_zero):
            return timex_zero[timeindex[idx]]
        return 0.0

    CHARGE = timex_zero[timeindex[0]] if (len(timeindex) > 0 and timeindex[0] > -1 and timeindex[0] < len(timex_zero)) else -1
    
    TP_index = findTPint(timeindex, timex, temp2)
    TP = timex_zero[TP_index] if (TP_index and TP_index < len(timex_zero)) else 0.
    
    DRYe = get_idx_time(1)
    FCs = get_idx_time(2)
    FCe = get_idx_time(3)
    SCs = get_idx_time(4)
    SCe = get_idx_time(5)
    DROP = get_idx_time(6)
    COOL = get_idx_time(7)

    events: List[Tuple[float, str]] = [
        (CHARGE, 'CHARGE'),
        (TP, 'TP'),
        (DRYe, 'DRY End'),
        (FCs, 'FCs'),
        (FCe, 'FCe'),
        (SCs, 'SCs'),
        (SCe, 'SCe'),
        (DROP, 'DROP'),
        (COOL, 'COOL'),
    ]

    # 使用 StringIO 在内存中构建 CSV
    output = io.StringIO()
    writer = csv.writer(output, delimiter='\t')
    
    # 1. Header Info Row
    raw_roastdate = profile.get('roastdate', '')
    raw_roasttime = profile.get('roasttime', '')
    
    decoded_roastdate = decodeLocalStrict(raw_roastdate)
    decoded_roasttime = decodeLocalStrict(raw_roasttime)

    date_str = format_date_string(decoded_roastdate)
    time_str = format_time_string(decoded_roasttime)
    
    header_info = [
        'Date:' + date_str,
        'Unit:' + str(profile.get('mode', '')),
        'CHARGE:' + (eventtime2string(CHARGE) if CHARGE > 0 else ('' if CHARGE < 0 else '00:00')),
        'TP:' + eventtime2string(TP),
        'DRYe:' + eventtime2string(DRYe),
        'FCs:' + eventtime2string(FCs),
        'FCe:' + eventtime2string(FCe),
        'SCs:' + eventtime2string(SCs),
        'SCe:' + eventtime2string(SCe),
        'DROP:' + eventtime2string(DROP),
        'COOL:' + eventtime2string(COOL),
        'Time:' + time_str
    ]
    writer.writerow(header_info)

    # 2. Columns Header
    extra_headers = []
    if 'extraname1' in profile and 'extraname2' in profile:
        names1 = profile['extraname1']
        names2 = profile['extraname2']
        for i in range(extradevices):
            n1 = str(names1[i]) if i < len(names1) else ""
            n2 = str(names2[i]) if i < len(names2) else ""
            extra_headers.extend([n1, n2])
    
    headrow = ['Time1', 'Time2', 'ET', 'BT', 'Event'] + extra_headers
    writer.writerow(headrow)

    # 3. Data Loop (只保留有 Event 的行)
    events_set = set()
    
    for i, tx in enumerate(timex_zero):
        # Event Detection
        event: str = ''
        for ev in events:
            if ev[1] not in events_set and (ev[0] != 0 or (ev[1] == 'CHARGE' and ev[0] != -1)):
                if abs(tx - ev[0]) < 0.5:
                    event = ev[1]
                    events_set.add(ev[1])
                    break
        
        # 如果当前行包含事件，则写入
        if event:
            # Time2
            if tx >= CHARGE >= 0:
                di, mo = divmod(tx - CHARGE, 60)
                time2 = f'{di:02.0f}:{mo:02.0f}'
            else:
                time2 = ''

            # Time1
            di, mo = divmod(tx, 60)
            time1 = f'{di:02.0f}:{mo:02.0f}'

            extratemps = []
            if extradevices > 0 and 'extratemp1' in profile and 'extratemp2' in profile:
                et1 = profile['extratemp1']
                et2 = profile['extratemp2']
                for j in range(extradevices):
                    val1 = str(et1[j][i]) if (j < len(et1) and i < len(et1[j])) else '-1'
                    extratemps.append(val1)
                    val2 = str(et2[j][i]) if (j < len(et2) and i < len(et2[j])) else '-1'
                    extratemps.append(val2)
            
            t1_val = str(temp1[i]) if i < len(temp1) else ""
            t2_val = str(temp2[i]) if i < len(temp2) else ""

            writer.writerow([str(time1), str(time2), t1_val, t2_val, str(event)] + extratemps)
            
    return output.getvalue()

# ==========================================
# Streamlit UI
# ==========================================

st.set_page_config(page_title="Alog 转 CSV 批处理工具", layout="centered")

st.title("☕ Artisan Alog 转 CSV 工具")
st.markdown("""
此工具用于将 Artisan 的 `.alog` 文件批量转换为 `.csv` 文件。
**输出规则：**
1. 保留文件头部的汇总信息。
2. 表格部分**只保留包含事件（CHARGE, TP, FCs 等）的行**。
""")

uploaded_files = st.file_uploader(
    "上传 .alog 文件 (支持多选)", 
    type=['alog'], 
    accept_multiple_files=True
)

if uploaded_files:
    # 内存中的 ZIP 文件缓冲区
    zip_buffer = io.BytesIO()
    
    processed_count = 0
    error_count = 0
    
    progress_bar = st.progress(0)
    status_text = st.empty()
    
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        for idx, uploaded_file in enumerate(uploaded_files):
            file_name = uploaded_file.name
            status_text.text(f"正在处理: {file_name}...")
            
            try:
                # 读取并解码内容
                content_bytes = uploaded_file.read()
                content_str = content_bytes.decode('utf-8')
                
                # 解析逻辑：先试 JSON，再试 AST
                try:
                    profile_data = json.loads(content_str)
                except json.JSONDecodeError:
                    try:
                        profile_data = ast.literal_eval(content_str)
                    except Exception:
                        st.error(f"文件 {file_name} 解析失败：无法识别的数据格式。")
                        error_count += 1
                        continue

                # 转换数据
                csv_content = process_profile_data(profile_data)
                
                if csv_content:
                    # 将 CSV 写入 ZIP
                    new_filename = file_name.rsplit('.', 1)[0] + ".csv"
                    zf.writestr(new_filename, csv_content)
                    processed_count += 1
                else:
                    st.warning(f"文件 {file_name} 跳过：缺少必要数据 (timex, temp1 等)。")
                    error_count += 1
                    
            except Exception as e:
                st.error(f"处理 {file_name} 时发生未知错误: {e}")
                error_count += 1
            
            # 更新进度条
            progress_bar.progress((idx + 1) / len(uploaded_files))

    status_text.text("处理完成！")
    
    # 结果摘要
    if processed_count > 0:
        st.success(f"成功转换 {processed_count} 个文件。")
        
        # 提供 ZIP 下载按钮
        zip_buffer.seek(0)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        st.download_button(
            label="📦 下载所有 CSV 文件 (ZIP)",
            data=zip_buffer,
            file_name=f"converted_roasts_{timestamp}.zip",
            mime="application/zip"
        )
    else:
        st.warning("没有生成任何有效的文件。")

    if error_count > 0:
        st.warning(f"有 {error_count} 个文件处理失败，详情见上方提示。")
