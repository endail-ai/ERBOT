import gspread
from oauth2client.service_account import ServiceAccountCredentials
from selenium import webdriver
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

SEARCH_PAGE_URL = "https://medixhms.com/Live/MedixV2/#/MedixV2/billing/patient/list"
BASE_URL = "https://medixhms.com/Live/MedixV2/" 
MEDIX_LEGACY_URL = "https://medixhms.com/LIVE/MedixHMS/"

PHIC_MAP = {
    "LIFETIME": "SC", "EMPLOYED (GOVERNMENT)": "GSIS", "EMPLOYED (PRIVATE)": "SSS",
    "OFW": "OWWA", "SENIOR CITIZEN": "SC", "POINT OF SERVICE": "POS",
    "INDIGENT": "IND", "INDIVIDUALLY PAYING": "IPP", "PWD": "IPP"
}

def connect_to_sheets():
    scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
    creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
    client = gspread.authorize(creds)
    month = datetime.now().strftime("%B").upper()
    s1 = client.open_by_url(WB1_URL).worksheet(month)
    s2 = client.open_by_url(WB2_URL).worksheet("masterlist")
    s3 = client.open_by_url(WB3_URL).worksheet(month)
    return s1, s2, s3, month

def search_and_open(driver, h_id, t_id):
    try:
        driver.get(SEARCH_PAGE_URL)
        wait = WebDriverWait(driver, 10)
        p_box = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "input[formcontrolname='patientNo']")))
        t_box = driver.find_element(By.CSS_SELECTOR, "input[formcontrolname='transactionNo']")
        driver.execute_script("arguments[0].value = '';", p_box)
        driver.execute_script("arguments[0].value = '';", t_box)
        p_box.send_keys(str(h_id))
        t_box.send_keys(str(t_id))
        search_btn = driver.find_element(By.XPATH, "//button[contains(., 'SEARCH')]")
        driver.execute_script("arguments[0].click();", search_btn)
        time.sleep(1.5)
        res = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "td.patient-name")))
        driver.execute_script("arguments[0].click();", res)
        wait.until(EC.presence_of_element_located((By.CLASS_NAME, "fullName")))
        return True
    except: return False

def get_phic_and_posted(driver):
    try:
        tabs = driver.find_elements(By.CLASS_NAME, "p-tabview-title")
        app_tab = [t for t in tabs if "APPLICATION ENTRY" in t.get_attribute("innerText").upper()][0]
        proc_tab = [t for t in tabs if "PROCESSING" in t.get_attribute("innerText").upper()][0]
        is_posted = "p-disabled" not in proc_tab.find_element(By.XPATH, "./ancestor::li").get_attribute("class")
        driver.execute_script("arguments[0].click();", app_tab)
        cat_t, pin_v, dep_t = "", "", ""
        for _ in range(5):
            cat_t = driver.find_element(By.CSS_SELECTOR, "#drpMemberCategory .p-dropdown-label").get_attribute("innerText").strip().upper()
            dep_t = driver.find_element(By.CSS_SELECTOR, "#ddDependentType .p-dropdown-label").get_attribute("innerText").strip().upper()
            pin_v = re.sub(r'\D', '', driver.find_element(By.CSS_SELECTOR, "#txtMemberPIN input").get_attribute("value"))
            if cat_t and "SELECT" not in cat_t: break
            time.sleep(0.3)
        driver.execute_script("arguments[0].click();", [t for t in tabs if "BILLING" in t.get_attribute("innerText").upper()][0])
        if not is_posted or "SELECT" in cat_t: return is_posted, "BILL ONLY", pin_v
        has_cps = any(x in dep_t for x in ["CHILD", "PARENT", "SPOUSE"])
        base = PHIC_MAP.get(cat_t, "BILL ONLY")
        return is_posted, f"{base}{'-D' if has_cps else '-M'}", pin_v
    except: return False, "BILL ONLY", ""

def get_billing_requirements(driver):
    reqs = []
    try:
        sections = driver.find_elements(By.TAG_NAME, "p-fieldset")
        for s in sections:
            header = s.find_element(By.CLASS_NAME, "text-xl").get_attribute("innerText").upper()
            if "XRAY" in header or "LABORATORY" in header:
                toggler = s.find_element(By.CLASS_NAME, "p-fieldset-toggler")
                if "pi-plus" in toggler.get_attribute("class"):
                    driver.execute_script("arguments[0].click();", toggler)
                    time.sleep(0.5)
                rows = s.find_elements(By.CLASS_NAME, "particilarDescriptionClass")
                for r in rows:
                    txt = r.get_attribute("innerText").strip().upper()
                    if "XRAY" in header: reqs.append({"item": txt, "area": "RADIOLOGY"})
                    elif any(x in txt for x in ["ECG", "ABG"]): reqs.append({"item": txt, "area": "DIAGNOSTIC"})
    except: pass
    return reqs

def get_true_last_row_wb2(tab):
    col_a = tab.col_values(1)
    for i in range(len(col_a)-1, -1, -1):
        if col_a[i].strip(): return i + 1
    return 1

def run_bot():
    edge_options = EdgeOptions()
    edge_options.add_argument('--ignore-certificate-errors')
    edge_options.add_experimental_option('excludeSwitches', ['enable-logging'])
    edge_options.add_experimental_option("detach", True)
    driver = webdriver.Edge(options=edge_options)
    
    driver.get(MEDIX_LEGACY_URL)
    driver.execute_script(f"window.open('{SEARCH_PAGE_URL}', '_blank');") 
    driver.switch_to.window(driver.window_handles[1])
    
    s1, s2, s3, month = connect_to_sheets()
    print(f"🚀 Bot V58 Active! Numerical formatting enabled.")

    while True:
        try:
            # --- WB1 PROCESS ---
            data1 = s1.get("A1:D3500", pad_values=True)
            for i in range(len(data1)-1, 0, -1):
                r = data1[i]
                if r[2] and r[3] and not r[1]: 
                    r_idx, h_id, t_id = i + 1, r[2].strip(), r[3].strip()
                    if search_and_open(driver, h_id, t_id):
                        name = driver.find_element(By.CLASS_NAME, "fullName").text.strip()
                        raw_svc = driver.find_element(By.CLASS_NAME, "typeOfService").text.strip().upper()
                        svc = "PEDIATRICS" if "PEDIA" in raw_svc else ("OBSTETRICS" if "OB" in raw_svc else raw_svc.split("-")[-1].strip())
                        adm = driver.find_element(By.CLASS_NAME, "admissionDateTime").text.strip()
                        encoder = driver.find_element(By.XPATH, "//p[contains(text(), 'WELCOME')]").text.replace("WELCOME, ", "").split(",")[0].strip()
                        posted, cat, pin = get_phic_and_posted(driver)
                        reqs = get_billing_requirements(driver)
                        try: dch = driver.find_element(By.CLASS_NAME, "dischargeDateTime").text.strip()
                        except: dch = ""

                        if not dch:
                            if posted: s1.update_cell(r_idx, 2, "PATIENT NOT YET DISCHARGED")
                            else:
                                # USE USER_ENTERED to preserve numeric ID in Col C
                                vals = [[name, h_id, t_id, svc, adm, cat, "NOT APPLICABLE", "", "", "", "", encoder]]
                                s1.update(values=vals, range_name=f"B{r_idx}:M{r_idx}", value_input_option='USER_ENTERED')
                                s1.update_cell(r_idx, 27, pin)
                        else:
                            dt = datetime.strptime(dch, "%m/%d/%Y %I:%M %p")
                            m = random.randint(10, 15)
                            st = (dt - timedelta(minutes=m)).strftime("%I:%M %p")
                            cf4 = "NOT APPLICABLE" if cat == "BILL ONLY" else "INC. CF4 EXCLUDING DRUGS & MEDS"
                            vals = [[name, h_id, t_id, svc, adm, cat, cf4, st, dt.strftime("%I:%M %p"), f"0:{m:02d}:00", dch, encoder]]
                            s1.update(values=vals, range_name=f"B{r_idx}:M{r_idx}", value_input_option='USER_ENTERED')
                            s1.update_cell(r_idx, 27, pin)
                            if s2 and cat != "BILL ONLY" and reqs:
                                last = get_true_last_row_wb2(s2)
                                today = datetime.now().strftime("%m/%d/%Y")
                                rows_2 = [[name, h_id, "EMERGENCY", dch.split(" ")[0], x['item'], x['area'], encoder, today, "PENDING"] for x in reqs]
                                s2.update(values=rows_2, range_name=f"A{last+1}:I{last+len(rows_2)}", value_input_option='USER_ENTERED')
                        print(f"✅ Sync WB1: {name}"); driver.get(SEARCH_PAGE_URL); break

            # --- WB3 PROCESS ---
            data3 = s3.get("A1:D3500", pad_values=True)
            for i in range(len(data3)-1, 0, -1):
                r = data3[i]
                if r[1] and r[2] and not r[3]:
                    r_idx, h_id, t_id = i + 1, r[1].strip(), r[2].strip()
                    if search_and_open(driver, h_id, t_id):
                        name = driver.find_element(By.CLASS_NAME, "fullName").text.strip()
                        raw_svc = driver.find_element(By.CLASS_NAME, "typeOfService").text.strip().upper()
                        svc = "FAM MED" if "FAMILY AND COMMUNITY MEDICINE" in raw_svc else "BUCAS"
                        encoder = driver.find_element(By.XPATH, "//p[contains(text(), 'WELCOME')]").text.replace("WELCOME, ", "").split(",")[0].strip()
                        adm_r = driver.find_element(By.CLASS_NAME, "admissionDateTime").text.strip().split(" ")
                        try: dch_w = driver.find_element(By.CLASS_NAME, "dischargeDateTime").text.strip()
                        except: dch_w = ""
                        dch_d, dch_t = (dch_w.split(" ")[0], f"{dch_w.split(' ')[1]} {dch_w.split(' ')[2]}") if dch_w else (datetime.now().strftime("%m/%d/%Y"), datetime.now().strftime("%I:%M %p"))
                        m = random.randint(1, 2)
                        st = (datetime.strptime(f"{dch_d} {dch_t}", "%m/%d/%Y %I:%M %p") - timedelta(minutes=m)).strftime("%I:%M %p")
                        amt = "0.00"
                        try:
                            row = driver.find_element(By.XPATH, "//tr[td[contains(text(), 'GRAND TOTAL')]]")
                            amt = row.find_element(By.CLASS_NAME, "text-1xl").text.strip().replace(",", "") # Strip commas for numeric parse
                        except: pass
                        vals3 = [[name, svc, adm_r[0], f"{adm_r[1]} {adm_r[2]}", dch_d, dch_t, st, dch_t, f"0:{m:02d}:00", encoder, amt]]
                        s3.update(values=vals3, range_name=f"D{r_idx}:N{r_idx}", value_input_option='USER_ENTERED')
                        print(f"✅ Sync WB3: {name}"); driver.get(SEARCH_PAGE_URL); break

            time.sleep(1)
        except Exception as e:
            if "Token" in str(e): s1, s2, s3, month = connect_to_sheets()
            time.sleep(5)

if __name__ == "__main__":
    run_bot()