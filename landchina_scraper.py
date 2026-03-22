"""
处理新窗口的详情页爬虫
使用模拟鼠标点击 + 数据清洗 + 年份筛选
"""
import time
import csv
import json
import yaml
import os
import tempfile
import shutil
import re
import argparse
from datetime import datetime
from DrissionPage import ChromiumPage, ChromiumOptions


# CSV 字段定义
CSV_FIELDS = [
    '电子监管号', '项目名称', '项目位置', '土地面积(㎡)', '土地用途',
    '供地方式', '土地使用年限', '容积率', '土地使用权人', '行业分类',
    '成交价格(万元)', '签订日期', '详情页URL', '抓取时间'
]


def clean_detail_data(raw_data, detail_url):
    """清洗和标准化详情数据"""
    cleaned = {}

    # 基础字段直接复制
    for field in ['电子监管号', '项目名称', '项目位置']:
        if field in raw_data and raw_data[field]:
            cleaned[field] = raw_data[field].strip()

    # 签订日期
    for key, value in raw_data.items():
        if '签订日期' in key or '约定签订时间' in key:
            value_str = str(value).strip()
            if value_str and len(value_str) < 30:
                cleaned['签订日期'] = value_str
                break

    # 土地面积 - 多种模式提取
    area_value = None
    for key, value in raw_data.items():
        value_str = str(value)

        # 模式1: "土地面积(㎡)：20566.75"
        match = re.search(r'土地面积[（(]㎡[）)]?\s*[：:]\s*([\d,]+\.?\d*)', value_str)
        if match:
            area_value = match.group(1).replace(',', '')
            break

        # 模式2: 直接从值中提取数字
        match = re.search(r'(\d{3,8}\.?\d*)\s*㎡', value_str)
        if match:
            area_value = match.group(1).replace(',', '')
            break

        # 模式3: 查找包含大面积数字的值
        match = re.search(r'(\d{4,}\.?\d*)', value_str)
        if match:
            num = float(match.group(1).replace(',', ''))
            if 100 < num < 100000000:  # 合理面积范围
                area_value = match.group(1).replace(',', '')
                break

    if area_value:
        cleaned['土地面积(㎡)'] = area_value

    # 土地用途
    for key, value in raw_data.items():
        if '土地用途' in key:
            value_str = str(value).strip()
            # 移除 "供地方式：" 等后缀
            value_str = re.split(r'\s*供地方式\s*|\s*出让方式\s*', value_str)[0]
            value_str = value_str.replace('\t', ' ').strip()
            if value_str and len(value_str) < 50 and '供地方式' not in value_str:
                cleaned['土地用途'] = value_str
                break

    # 供地方式
    for key, value in raw_data.items():
        if '供地方式' in key:
            value_str = str(value).strip()
            # 提取具体的供地方式
            methods = ['挂牌出让', '协议出让', '划拨', '租赁', '拍卖出让', '招标出让', '作价出资']
            for method in methods:
                if method in value_str:
                    cleaned['供地方式'] = method
                    break
            if '供地方式' not in cleaned and value_str and len(value_str) < 30:
                # 过滤掉包含其他信息的值
                if not any(word in value_str for word in ['下限', '上限', '约定', '交地']):
                    cleaned['供地方式'] = value_str
            if '供地方式' in cleaned:
                break

    # 土地使用年限
    for key, value in raw_data.items():
        if '土地使用年限' in key or '使用年限' in key or '出让年限' in key:
            value_str = str(value).strip()
            match = re.search(r'(\d+)', value_str)
            if match:
                years = int(match.group(1))
                if 0 < years < 100:  # 合理年限范围
                    cleaned['土地使用年限'] = str(years)
                break

    # 容积率
    for key, value in raw_data.items():
        if '容积率' in key:
            value_str = str(value).strip()
            # 优先提取上限
            match = re.search(r'上限\s*[:：]\s*(\d+\.?\d*)', value_str)
            if match:
                cleaned['容积率'] = match.group(1)
                break
            # 其次提取下限
            match = re.search(r'下限\s*[:：]\s*(\d+\.?\d*)', value_str)
            if match:
                cleaned['容积率'] = match.group(1)
                break
            # 直接提取数字
            match = re.search(r'(\d+\.?\d*)', value_str)
            if match:
                cleaned['容积率'] = match.group(1)
                break
            if '容积率' in cleaned:
                break

    # 土地使用权人
    for key, value in raw_data.items():
        if '土地使用权人' in key:
            value_str = str(value).strip()
            if value_str and len(value_str) < 100 and '代建' not in value_str:
                cleaned['土地使用权人'] = value_str
                break

    # 行业分类
    if '行业分类' in raw_data:
        cleaned['行业分类'] = raw_data['行业分类'].strip()

    # 项目位置 - 多种模式提取
    location_value = None
    for key, value in raw_data.items():
        if '位置' in key or '地点' in key or '座落' in key:
            value_str = str(value).strip()
            if value_str and len(value_str) > 3 and len(value_str) < 200:
                # 过滤掉明显不是位置的值
                if not any(word in value_str for word in ['供地方式', '出让', '面积', '年限', '万元']):
                    location_value = value_str
                    break

    # 如果从键值对没找到，尝试从所有值中查找位置特征
    if not location_value:
        for key, value in raw_data.items():
            value_str = str(value).strip()
            # 查找包含典型位置特征的值
            if any(kw in value_str for kw in ['区', '镇', '路', '街道', '县', '市', '省', '村', '号', '工业园', '开发区']):
                # 排除包含其他关键字的值
                if not any(kw in value_str for kw in ['出让', '协议', '挂牌', '划拨', '租赁', '万元', '年限', '面积㎡', '容积率']):
                    if len(value_str) > 5 and len(value_str) < 150:
                        location_value = value_str
                        break

    if location_value:
        cleaned['项目位置'] = location_value

    # 成交价格 - 多种模式提取
    price_value = None
    price_keys = ['成交价格(万元)', '成交价格', '出让价格', '成交金额', '出让金', '土地出让金']

    for price_key in price_keys:
        if price_key in raw_data:
            value_str = str(raw_data[price_key]).strip()
            # 如果值是纯数字或带逗号的数字，直接使用
            # 如果值包含"万元"或"元"，提取数字部分
            if value_str:
                # 提取数字（含逗号分隔符）
                match = re.search(r'([\d,]+\.?\d*)', value_str)
                if match:
                    price_num = match.group(1).replace(',', '')
                    # 验证是合理的价格范围
                    try:
                        price = float(price_num)
                        if price > 0:
                            price_value = price_num
                            break
                    except:
                        pass

    if price_value:
        cleaned['成交价格(万元)'] = price_value

    # 添加元数据
    cleaned['详情页URL'] = detail_url
    cleaned['抓取时间'] = datetime.now().isoformat()

    return cleaned


def extract_detail_from_tab(tab):
    """从标签页提取详情数据"""

    js_extract = '''
    var result = {};
    var tables = document.querySelectorAll('table');
    for (var t = 0; t < tables.length; t++) {
        var rows = tables[t].querySelectorAll('tr');
        for (var r = 0; r < rows.length; r++) {
            var cells = rows[r].querySelectorAll('td, th');
            if (cells.length >= 2) {
                var key = cells[0].textContent.trim();
                var value = cells[1].textContent.trim();
                if (key && value && key.length < 50 && value.length < 500) {
                    if (!result[key] || result[key].length < value.length) {
                        result[key] = value;
                    }
                }
            }
        }
    }
    var bodyText = document.body.innerText;
    var patterns = {
        '电子监管号': /电子监管号\\s*[：:]\\s*([^\\n\\r]{5,50})/,
        '项目名称': /项目名称\\s*[：:]\\s*([^\\n\\r]{5,100})/,
        '项目位置': /项目位置\\s*[：:]\\s*([^\\n\\r]{5,200})/,
        '土地面积(㎡)': /土地面积[（(]㎡[）)]?\\s*[：:]\\s*([^\\n\\r]{3,50})/,
        '土地用途': /土地用途\\s*[：:]\\s*([^\\n\\r]{2,30})/,
        '供地方式': /供地方式\\s*[：:]\\s*([^\\n\\r]{2,20})/,
        '土地使用年限': /土地使用年限\\s*[：:]\\s*([^\\n\\r]{1,20})/,
        '容积率': /容积率\\s*[：:]\\s*([^\\n\\r]{1,20})/,
        '约定容积率': /约定容积率\\s*[：:]\\s*([^\\n\\r]{1,20})/,
        '土地使用权人': /土地使用权人\\s*[：:]\\s*([^\\n\\r]{2,100})/,
        '行业分类': /行业分类\\s*[：:]\\s*([^\\n\\r]{2,30})/,
        '成交价格(万元)': /成交价格[（(]万元[）)]?\\s*[：:]\\s*([\\d,]+\\.?\\d*)/,
        '成交价格': /成交价格\\s*[：:]\\s*([\\d,]+\\.?\\d*)/,
        '出让价格': /出让价格\\s*[：:]\\s*([\\d,]+\\.?\\d*)/,
        '成交金额': /成交金额\\s*[：:]\\s*([\\d,]+\\.?\\d*)/,
        '出让金': /出让金\\s*[：:]\\s*([\\d,]+\\.?\\d*)/,
        '土地出让金': /土地出让金\\s*[：:]\\s*([\\d,]+\\.?\\d*)/,
        '签订日期': /签订日期\\s*[：:]\\s*([^\\n\\r]{5,30})/
    };
    for (var key in patterns) {
        if (!result[key]) {
            var match = bodyText.match(patterns[key]);
            if (match) {
                result[key] = match[1].trim();
            }
        }
    }

    return result;
    '''

    try:
        return tab.run_js(js_extract)
    except Exception as e:
        print(f'    提取失败: {e}')
        return {}


def scrape_with_new_window(target_year="2015", target_count=3, headless=True):
    """使用模拟鼠标点击抓取详情页"""

    # 加载配置
    with open('config/config.yaml', 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    bright_data = config.get('bright_data', {})
    host = bright_data.get('host')
    port = bright_data.get('port')
    username = bright_data.get('username')
    password = bright_data.get('password')

    # 创建代理扩展
    temp_dir = tempfile.mkdtemp()
    extension_dir = os.path.join(temp_dir, 'proxy_auth')
    os.makedirs(extension_dir, exist_ok=True)

    manifest = {
        "version": "1.0.0",
        "manifest_version": 2,
        "name": "Proxy Auth",
        "permissions": ["proxy", "tabs", "webRequest", "webRequestBlocking", "<all_urls>"],
        "background": {"scripts": ["background.js"]}
    }
    with open(os.path.join(extension_dir, 'manifest.json'), 'w') as f:
        json.dump(manifest, f)

    background_js = f'''
var config = {{
    mode: "fixed_servers",
    rules: {{
        singleProxy: {{
            scheme: "http",
            host: "{host}",
            port: parseInt({port})
        }},
        bypassList: []
    }}
}};
chrome.proxy.settings.set({{value: config, scope: "regular"}}, function() {{}});
chrome.webRequest.onAuthRequired.addListener(
    function(details) {{
        return {{
            authCredentials: {{
                username: "{username}",
                password: "{password}"
            }}
        }};
    }},
    {{urls: ["<all_urls>"]}},
    ["blocking"]
);
'''
    with open(os.path.join(extension_dir, 'background.js'), 'w') as f:
        f.write(background_js)

    co = ChromiumOptions()
    co.set_argument('--load-extension', extension_dir)
    co.set_argument('--disable-blink-features=AutomationControlled')

    if headless:
        co.set_argument('--headless')
        co.set_argument('--disable-gpu')

    page = ChromiumPage(addr_or_opts=co)

    try:
        print('=' * 60)
        print(f'中国土地市场网爬虫 - {target_year}年')
        print('=' * 60)
        print('等待代理扩展加载...')
        time.sleep(5)

        print('[步骤1] 访问列表页...')
        page.get('https://www.landchina.com/#/resultNotice')

        print('等待 Vue 应用加载...')
        time.sleep(12)

        # 等待表格数据加载
        print('等待表格数据加载...')
        for retry in range(15):
            tables = page.eles('xpath://table')
            if tables:
                rows = tables[0].eles('xpath://tr')
                data_rows = []
                for row in rows:
                    cells = row.eles('xpath://td')
                    if len(cells) >= 4:
                        data_rows.append(cells)
                if len(data_rows) > 0:
                    print(f'[OK] 找到 {len(data_rows)} 条数据')
                    break
            print(f'  等待中... (第 {retry + 1} 次)')
            time.sleep(2)
        else:
            print('[X] 页面加载超时')
            return []

        # 设置日期筛选
        print(f'\n[步骤2] 设置日期筛选为 {target_year} 年...')
        date_inputs = page.eles('xpath://input[@type="text"]')
        date_inputs.extend(page.eles('xpath://input[@placeholder]'))

        start_input = None
        end_input = None
        for inp in date_inputs:
            placeholder = inp.attr('placeholder') or ''
            if any(kw in placeholder for kw in ['开始', '起始', 'from', 'start', '起']):
                start_input = inp
            elif any(kw in placeholder for kw in ['结束', '截止', 'to', 'end', '止']):
                end_input = inp

        if start_input:
            start_input.clear()
            start_input.input(f'{target_year}-01-01')
            time.sleep(0.5)

        if end_input:
            end_input.clear()
            end_input.input(f'{target_year}-12-31')
            time.sleep(0.5)

        # 点击查询按钮
        buttons = page.eles('xpath://button')
        for btn in buttons:
            text = btn.text
            if '查询' in text or '搜索' in text:
                btn.click()
                print('[OK] 日期筛选已设置')
                time.sleep(3)
                break

        # 等待筛选后的数据加载
        print('等待筛选后数据加载...')
        time.sleep(3)

        all_details = []
        max_fetch = target_count + 20  # 多抓一些，因为需要年份筛选

        # ============ 抓取循环 ============
        current_page_row = 0  # 当前页面的行索引
        page_num = 1  # 当前页码
        processed_count = 0  # 已处理的总数

        # 进度显示条
        def show_progress(current, total, page_num, name="", status="正在抓取"):
            pct = int(current / total * 100) if total > 0 else 0
            bar_len = 20
            filled = int(bar_len * current / total) if total > 0 else 0
            bar = '=' * filled + '-' * (bar_len - filled)
            name_display = f" {name[:15]}" if name else ""
            print(f'\r[{status}] {pct}% [{bar}] {current}/{total} P{page_num}{name_display}', end='', flush=True)

        while len(all_details) < target_count:
            i = current_page_row
            show_progress(len(all_details), target_count, page_num, status="抓取中")

            try:
                # 每次重新获取元素（防止失效）
                tables = page.eles('xpath://table')
                if not tables:
                    print('  [!] 未找到表格')
                    break

                rows = tables[0].eles('xpath://tr')
                data_rows = []
                for row in rows:
                    cells = row.eles('xpath://td')
                    if len(cells) >= 4:
                        data_rows.append(cells)

                # 如果到达页面末尾，尝试翻页
                if i >= len(data_rows):
                    print(f'\n[*] 第{page_num}页已完，尝试翻页...')

                    # 多种方式查找下一页按钮
                    next_btn = None

                    # 方法1: 查找带文本"下一页"的按钮
                    buttons = page.eles('xpath://button')
                    for btn in buttons:
                        btn_text = btn.text or ''
                        if '下一页' in btn_text:
                            next_btn = btn
                            break

                    # 方法2: 查找 li 元素中的"下一页"
                    if not next_btn:
                        page_elements = page.eles('xpath://li[@class]')
                        for elem in page_elements:
                            elem_text = elem.text or ''
                            elem_class = elem.attr('class') or ''
                            if '下一页' in elem_text or ('next' in elem_class.lower()):
                                next_btn = elem
                                break

                    # 方法3: 查找所有可点击元素
                    if not next_btn:
                        all_clickable = page.eles('xpath://*[@onclick or @class]')
                        for elem in all_clickable:
                            elem_text = elem.text or ''
                            elem_class = elem.attr('class') or ''
                            if '下一页' in elem_text or ('next' in elem_class.lower() and 'pagination' in elem_class.lower()):
                                next_btn = elem
                                break

                    # 方法4: 尝试查找数字2（下一页）
                    if not next_btn:
                        page_links = page.eles('xpath://a')
                        for link in page_links:
                            link_text = link.text or ''
                            if link_text.strip() == str(page_num + 1):
                                next_btn = link
                                break

                    if next_btn:
                        print(f'  → 点击下一页按钮')
                        # 滚动到按钮位置
                        next_btn.scroll.to_see()
                        time.sleep(0.5)
                        # 使用模拟鼠标点击
                        next_btn.click()
                        time.sleep(6)  # 等待新页面加载

                        current_page_row = 0  # 重置行索引
                        page_num += 1

                        # 验证页面确实变化了
                        new_tables = page.eles('xpath://table')
                        if new_tables:
                            new_rows = new_tables[0].eles('xpath://tr')
                            new_data_rows = []
                            for row in new_rows:
                                cells = row.eles('xpath://td')
                                if len(cells) >= 4:
                                    new_data_rows.append(cells)

                            # 获取第一条记录的ID
                            first_id = None
                            if new_data_rows and len(new_data_rows) > 0:
                                first_cell = new_data_rows[0][0].text or ''
                                first_id = first_cell[:15]

                            print(f'  → 已翻到第{page_num}页，本页{len(new_data_rows)}条，首条ID: {first_id}')
                        continue  # 继续下一轮循环
                    else:
                        print('\n[!] 未找到下一页按钮，结束抓取')
                        break

                tabs_before = page.tabs_count

                # 模拟鼠标点击
                data_rows[i][0].click()

                # 等待新标签页打开
                new_tab_opened = False
                for wait_iter in range(15):
                    time.sleep(1)
                    tabs_after = page.tabs_count
                    if tabs_after > tabs_before:
                        new_tab_opened = True
                        break

                if not new_tab_opened:
                    print('  [!] 无新标签页')
                    continue

                # 处理详情页
                try:
                    detail_tab = page.get_tab(page.latest_tab)
                    page.activate_tab(detail_tab.tab_id)
                    time.sleep(2)

                    detail_url = detail_tab.url
                    time.sleep(1)

                    # 提取原始数据
                    raw_data = extract_detail_from_tab(detail_tab)

                    if raw_data:
                        # 清洗数据
                        detail_data = clean_detail_data(raw_data, detail_url)

                        # 检查年份 - 从签订日期中提取
                        date_match = False
                        if '签订日期' in detail_data:
                            date_str = detail_data['签订日期']
                            if target_year in date_str:
                                date_match = True
                        elif detail_url:
                            # 也检查 URL 中是否有年份
                            if target_year in detail_url:
                                date_match = True

                        # 检查是否重复（通过电子监管号）
                        is_duplicate = False
                        if '电子监管号' in detail_data:
                            record_id = detail_data['电子监管号']
                            for existing in all_details:
                                if existing.get('电子监管号') == record_id:
                                    is_duplicate = True
                                    break

                        if date_match:
                            if not is_duplicate:
                                all_details.append(detail_data)
                                name = detail_data.get("项目名称", "N/A")
                                area = detail_data.get('土地面积(㎡)', 'N/A')
                                price = detail_data.get('成交价格(万元)', '')
                                price_display = f' 价格:{price}万' if price else ''
                                show_progress(len(all_details), target_count, page_num, name, status="OK")
                                print(f' | {area}㎡{price_display}')
                            else:
                                show_progress(len(all_details), target_count, page_num, status="--")
                                print()
                        else:
                            show_progress(len(all_details), target_count, page_num, status="x")
                            print()

                except Exception as e:
                    print(f'  [X] 详情处理错误: {e}')

                finally:
                    try:
                        detail_tab.close()
                    except:
                        pass
                    time.sleep(0.5)
                    list_tabs = page.tab_ids
                    if list_tabs:
                        page.activate_tab(list_tabs[0])
                    time.sleep(1)

                # 检查是否已达到目标数量
                if len(all_details) >= target_count:
                    print(f'\n[OK] 已达到目标数量 {target_count} 条')
                    break

                # 移动到下一行
                current_page_row += 1

            except Exception as e:
                error_msg = str(e)
                print(f'  [X] 出错: {error_msg[:100]}')
                current_page_row += 1
                # 如果连接断开，等待后重试
                if '断开' in error_msg or '连接' in error_msg:
                    time.sleep(3)
                continue

        # 保存结果 - CSV 和 JSON
        os.makedirs('output', exist_ok=True)

        csv_file = f'output/{target_year}_data.csv'
        json_file = f'output/{target_year}_data.json'

        # 保存 CSV
        with open(csv_file, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(all_details)

        # 保存 JSON
        output = {
            "metadata": {
                "scrape_time": datetime.now().isoformat(),
                "total_records": len(all_details),
                "target_year": target_year
            },
            "data": all_details
        }

        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

        print(f'\n{"=" * 60}')
        print(f'抓取完成!')
        print(f'{"=" * 60}')
        print(f'  目标年份: {target_year}')
        print(f'  目标数量: {target_count}')
        print(f'  实际获取: {len(all_details)} 条')
        print(f'  CSV文件: {csv_file}')
        print(f'  JSON文件: {json_file}')
        print(f'{"=" * 60}')

        if all_details:
            print(f'\n第一条数据示例:')
            for k, v in list(all_details[0].items())[:8]:
                if v:
                    print(f'  {k}: {v}')

        return all_details

    finally:
        page.quit()
        try:
            shutil.rmtree(temp_dir)
        except:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='中国土地市场网爬虫')
    parser.add_argument('--year', type=str, default='2015', help='目标年份 (默认: 2015)')
    parser.add_argument('--count', type=int, default=3, help='抓取数量 (默认: 3)')
    parser.add_argument('--no-headless', action='store_true', help='显示浏览器（默认静默运行）')

    args = parser.parse_args()

    scrape_with_new_window(
        target_year=args.year,
        target_count=args.count,
        headless=not args.no_headless
    )
