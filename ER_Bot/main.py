import gspread
from oauth2client.service_account import ServiceAccountCredentials
from selenium import webdriver
import selenium.webdriver.edge.webdriver 
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import time
import random
import re
from datetime import datetime, timedelta

# --- CONFIGURATION ---
WB1_URL = "https://docs.google.com/spreadsheets/d/1ZTKneEIacVzHsgGfyD8pCdo8IEQCILLRVmX_T5pTbbw/edit"
WB2_URL = "https://docs.google.com/spreadsheets/d/1xEdhn2d7ju1BzdQaYwvNfEKX1kZ2Da-TJZaMWZIAe-I/edit"
WB3_URL = "https://docs.google.com/spreadsheets/d/10YHYalx_aXfjy6oaspiviXe1cf8xwOX1EHQ6V9FAOik/edit"

BASE_URL = "https://medixhms.com/Live/MedixV2/" 
MEDIX_LEGACY_URL = "https://medixhms.com/LIVE/MedixHMS/"

PHIC_MAP = {
    "LIFETIME": "SC", "EMPLOYED (GOVERNMENT)": "GSIS", "EMPLOYED (PRIVATE)": "SSS",
    "OFW": "OWWA", "SENIOR CITIZEN": "SC", "POINT OF SERVICE": "POS",
    "INDIGENT": "IND", "INDIVIDUALLY PAYING": "IPP", "PWD": "IPP"
}

MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", 
          "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"]

def connect_to_sheets():
    scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
    creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
    client = gspread.authorize(creds)
    month = datetime.now().strftime("%B").upper()
    s1 = client.open_by_url(WB1_URL).worksheet(month)
    s2 = client.open_by_url(WB2_URL).worksheet("masterlist")
    s3 = client.open_by_url(WB3_URL).worksheet(month)
    return s1, s2, s3, month

def get_phic_and_posted(driver):
    """Checks Tab 3 status and retrieves PIN/Category."""
    try:
        tabs = driver.find_elements(By.CLASS_NAME, "p-tabview-title")
        app_tab = [t for t in tabs if "APPLICATION ENTRY" in t.get_attribute("innerText").upper()][0]
        proc_tab = [t for t in tabs if "PROCESSING" in t.get_attribute("innerText").upper()][0]
        
        # Check if posted (Processing tab enabled)
        is_posted = "p-disabled" not in proc_tab.find_element(By.XPATH, "./ancestor::li").get_attribute("class")
        
        driver.execute_script("arguments[0].click();", app_tab)
        cat_t, pin_v, dep_t = "", "", ""
        for _ in range(6):
            try:
                cat_t = driver.find_element(By.CSS_SELECTOR, "#drpMemberCategory .p-dropdown-label").get_attribute("innerText").strip().upper()
                dep_t = driver.find_element(By.CSS_SELECTOR, "#ddDependentType .p-dropdown-label").get_attribute("innerText").strip().upper()
                pin_v = re.sub(r'\D', '', driver.find_element(By.CSS_SELECTOR, "#txtMemberPIN input").get_attribute("value"))
                if cat_t and "SELECT" not in cat_t: break
            except: pass
            time.sleep(0.3)
        
        driver.execute_script("arguments[0].click();", [t for t in tabs if "BILLING" in t.get_attribute("innerText").upper()][0])
        if not is_posted or "SELECT" in cat_t or not cat_t: return is_posted, "BILL ONLY", pin_v
        
        has_cps = any(x in dep_t for x in ["CHILD", "PARENT", "SPOUSE"])
        base = PHIC_MAP.get(cat_t, "BILL ONLY")
        final_cat = f"{base}{'-D' if has_cps else '-M'}" if base != "BILL ONLY" else "BILL ONLY"
        return is_posted, final_cat, pin_v
    except: return False, "BILL ONLY", ""

def get_billing_requirements(driver):
    reqs = []
    try:
        sections = driver.find_elements(By.TAG_NAME, "p-fieldset")
        for s in sections:
            header = s.find_element(By.CLASS_NAME, "text-xl").get_attribute("innerText").upper()
            if "XRAY" in header or "LABORATORY" in header:
                driver.execute_script("arguments[0].scrollIntoView();", s)
                toggler = s.find_element(By.CLASS_NAME, "p-fieldset-toggler")
                if "pi-plus" in toggler.get_attribute("class"):
                    driver.execute_script("arguments[0].click();", toggler)
                    time.sleep(0.5)
                rows = s.find_elements(By.CLASS_NAME, "particilarDescriptionClass")
                for r in rows:
                    txt = r.get_attribute("innerText").strip().upper()
                    if "XRAY" in header: reqs.append({"item": txt, "area": "RADIOLOGY"})
                    elif any(x in txt for x in ["ECG", "ABG", "ELECTROCARDIOGRAPHY", "ARTERIAL BLOOD GAS"]):
                        reqs.append({"item": txt, "area": "DIAGNOSTIC"})
    except: pass
    return reqs

def get_billing_amount(driver):
    try:
        row = driver.find_element(By.XPATH, "//tr[td[contains(text(), 'GRAND TOTAL')]]")
        return row.find_element(By.CLASS_NAME, "text-1xl").get_attribute("innerText").strip().replace(",", "")
    except: return "0.00"

def calculate_time_math(dch_str, mode="long"):
    try:
        dt = datetime.strptime(dch_str.strip(), "%m/%d/%Y %I:%M %p")
        mins = random.randint(10, 15) if mode == "long" else random.randint(1, 2)
        st = (dt - timedelta(minutes=mins)).strftime("%I:%M %p")
        return st, dt.strftime("%I:%M %p"), f"0:{mins:02d}:00"
    except: return "", "", ""

def run_bot():
    edge_options = EdgeOptions()
    edge_options.add_argument('--ignore-certificate-errors')
    edge_options.add_experimental_option('excludeSwitches', ['enable-logging'])
    edge_options.add_experimental_option("detach", True)
    driver = webdriver.Edge(options=edge_options)
    
    driver.get(MEDIX_LEGACY_URL)
    driver.execute_script(f"window.open('{BASE_URL}', '_blank');") 
    driver.switch_to.window(driver.window_handles[1])
    
    s1, s2, s3, month = connect_to_sheets()
    print(f"\n🚀 Master Sync V65 Active! Monitoring: {month}")

    while True:
        try:
            # 1. Identify Screen
            try:
                web_id_raw = driver.find_element(By.CLASS_NAME, "patientNo").get_attribute("innerText").strip()
                web_id = web_id_raw.replace("#", "").lstrip("0")
                web_trans = driver.find_element(By.CLASS_NAME, "transactionNo").get_attribute("innerText").strip()
            except: web_id = None

            if web_id:
                # --- WORKBOOK 1 PROCESS ---
                # A:0, B:1(Name), C:2(ID)
                data1 = s1.get("A1:C3500", pad_values=True)
                for i in range(len(data1)-1, 0, -1):
                    if data1[i][2].strip().lstrip("0") == web_id and not data1[i][1].strip():
                        r_idx = i + 1
                        print(f"Syncing WB1: {web_id}")
                        
                        full_name = driver.find_element(By.CLASS_NAME, "fullName").text.strip()
                        raw_svc = driver.find_element(By.CLASS_NAME, "typeOfService").text.strip().upper()
                        svc = "PEDIATRICS" if "PEDIA" in raw_svc else ("OBSTETRICS" if "OB" in raw_svc else raw_svc.split("-")[-1].strip())
                        adm = driver.find_element(By.CLASS_NAME, "admissionDateTime").text.strip()
                        enc = driver.find_element(By.XPATH, "//p[contains(text(), 'WELCOME')]").text.replace("WELCOME, ", "").split(",")[0].strip()
                        
                        reqs = get_billing_requirements(driver)
                        posted, cat, pin = get_phic_and_posted(driver)
                        
                        try: dch = driver.find_element(By.CLASS_NAME, "dischargeDateTime").text.strip()
                        except: dch = ""

                        if not dch:
                            if posted: s1.update_cell(r_idx, 2, "PATIENT NOT YET DISCHARGED")
                            else:
                                vals = [[full_name, int(web_id), web_trans, svc, adm, cat, "NOT APPLICABLE", "", "", "", "", enc]]
                                s1.update(values=vals, range_name=f"B{r_idx}:M{r_idx}", value_input_option='USER_ENTERED')
                                s1.update_cell(r_idx, 27, pin)
                        else:
                            st, en, dur = calculate_time_math(dch, "long")
                            cf4 = "NOT APPLICABLE" if cat == "BILL ONLY" else "INC. CF4 EXCLUDING DRUGS & MEDS"
                            vals = [[full_name, int(web_id), web_trans, svc, adm, cat, cf4, st, en, dur, dch, enc]]
                            s1.update(values=vals, range_name=f"B{r_idx}:M{r_idx}", value_input_option='USER_ENTERED')
                            s1.update_cell(r_idx, 27, pin)
                            if cat != "BILL ONLY" and reqs:
                                rows_2nd = [[full_name, int(web_id), "EMERGENCY", dch.split(" ")[0], x['item'], x['area'], enc, datetime.now().strftime("%m/%d/%Y"), "PENDING"] for x in reqs]
                                s2.append_rows(rows_2nd, value_input_option='USER_ENTERED')
                        print(f"✅ Sync Successful."); break

                # --- WORKBOOK 3 PROCESS ---
                # A:0, B:1(ID), D:3(Name)
                data3 = s3.get("A1:D3500", pad_values=True)
                for i in range(len(data3)-1, 0, -1):
                    if data3[i][1].strip().lstrip("0") == web_id and not data3[i][3].strip():
                        r_idx = i + 1
                        print(f"Syncing WB3: {web_id}")
                        full_name = driver.find_element(By.CLASS_NAME, "fullName").text.strip()
                        raw_svc = driver.find_element(By.CLASS_NAME, "typeOfService").text.strip().upper()
                        svc = "FAM MED" if "FAMILY AND COMMUNITY MEDICINE" in raw_svc else "BUCAS"
                        enc = driver.find_element(By.XPATH, "//p[contains(text(), 'WELCOME')]").text.replace("WELCOME, ", "").split(",")[0].strip()
                        adm_r = driver.find_element(By.CLASS_NAME, "admissionDateTime").text.strip().split(" ")
                        
                        try: dch_w = driver.find_element(By.CLASS_NAME, "dischargeDateTime").get_attribute("innerText").strip()
                        except: dch_w = ""
                        dch_d, dch_t = (dch_w.split(" ")[0], f"{dch_w.split(' ')[1]} {dch_w.split(' ')[2]}") if dch_w else (datetime.now().strftime("%m/%d/%Y"), datetime.now().strftime("%I:%M %p"))
                        
                        st, en, dur = calculate_time_math(f"{dch_d} {dch_t}", "short")
                        amt = get_billing_amount(driver)
                        
                        # D:N Updates
                        vals3 = [[full_name, svc, adm_r[0], f"{adm_r[1]} {adm_r[2]}", dch_d, dch_t, st, dch_t, dur, enc, amt]]
                        # Fill ID and Trans automatically
                        s3.update(values=[[int(web_id), web_trans]], range_name=f"B{r_idx}:C{r_idx}", value_input_option='USER_ENTERED')
                        s3.update(values=vals3, range_name=f"D{r_idx}:N{r_idx}", value_input_option='USER_ENTERED')
                        print(f"✅ Sync Successful."); break

            time.sleep(1)
        except Exception as e:
            if "Token" in str(e): s1, s2, s3, month = connect_to_sheets()
            time.sleep(5)

if __name__ == "__main__":
    run_bot()