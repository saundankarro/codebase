import snowflake.snowpark as snowpark
from snowflake.snowpark.functions import lit, is_null
from snowflake.snowpark.types import DateType
from snowflake.snowpark.files import SnowflakeFile
import pandas as pd
import numpy as np
import fsspec
import s3fs
import openpyxl
from openpyxl import load_workbook
import os, sys, csv
import datetime, json
import xlrd
from itertools import zip_longest
from io import BytesIO
'''
    Sample Code to read an Excel file from an external stage in Snowflake and write each sheet to a csv in the defined external stage
    Helpful when trying to load Excel files into Snowflake as Snowflake does not natively support excel ingestion
    
    Inputs:-
        FILE_NAME_LIST - List of file names to convert
        INPUT_PATH - Location of the excel files to convert
        SHEET_INPUT - Input of the sheets to convert. Acceptable Inputs:-
            STR - single sheet to convert
            LIST - list of sheets to convert
            NULL/None/Empty - converts all sheet
        EXPORT_PATH - Location of the CSV files to place
        PASSED_LOGS - List of logs for the code to add onto

    Returns:-
    return [success,None,processed_csv,processed_excel,logs]
        STATUS - Status of the code
        ERROR_MSG - Any error or exception messages
        PROCESSED_CSV - The names of the CSV files that were created
        PROCESSED_EXCEL - The names of the Excel files used
        LOGS - Logs of the code run
'''

failed = "FAILED"
success = "SUCCESS"
partial = "PARTIAL_LOAD"


def add_logs(message: str):
    logs.append({"Execution Timestamp": timestamp(),"Message": message})

def timestamp():
    return datetime.datetime.now().astimezone(tz=None).strftime("%Y-%m-%d %H:%M:%S.%f%z")

def get_scoped_url(session, input_stg, excel):
    # Gets Scoped URL for excel files
    add_logs(f"Getting Scoped URL to load in {excel}")
    query = f"SELECT BUILD_SCOPED_FILE_URL('{input_stg}','{excel}', TRUE)"
    add_logs(f"Retrieved Scoped URL to load in {excel}")
    return session.sql(query).collect()[0][0]

def load_excel(file_stg, excel):
    add_logs(f"Loading in Excel")
    with SnowflakeFile.open(file_stg, "rb") as f:
        add_logs(f"Reading in Excel file")
        bio = BytesIO(f.read())

    add_logs(f"Bio:- {bio}")

    try:
        return pd.ExcelFile(bio)
    except Exception as e:
        return f"Corrupt Excel file {excel}: {str(e)}"

def check_for_sheets(session, file_stg, excel, sheet):
    # Function to check if the provided sheet is in the excel file(s)
    add_logs(f"Checking {excel} for sheets")
    fileType = excel.split(".")[-1]
    if fileType in ("xlsx","xls"):
        with SnowflakeFile.open(file_stg, "rb") as f:
            excel_file = pd.ExcelFile(f)
            if sheet in excel_file.sheet_names:
                add_logs(f"Found sheet {sheet} in {excel}")
                return True
            else:
                add_logs(f"Did not find sheet {sheet} in {excel}")
                return False


def convert_to_csv(session, file_stg, excel, sheets, export_path):
    # Wrapper to check if provided worksheets are in the excel before writing the worksheets to csv
    add_logs("Starting process to convert excel files to csv")
    output_files = []
    sheet_names = []
    with SnowflakeFile.open(file_stg, "rb") as f:
        xl = pd.ExcelFile(f)
        xl_sheets = xl.sheet_names
        add_logs(f"Sheets:- {sheets}")
        if sheets is None:
            add_logs(f"Starting process to convert all sheets from excel file {excel} to csv")
            csv_sheets = xl_sheets
            add_logs(f"CSV Sheets:- {csv_sheets}")
        elif isinstance(sheets,str):
            add_logs(f"Starting process to convert sheet {sheets} from excel file {excel} to csv")
            csv_sheets = [sheets]
            add_logs(f"CSV Sheets:- {csv_sheets}")
        elif isinstance(sheets,list):
            add_logs(f"Starting process to convert the following sheets {sheets} from excel file {excel} to csv")
            csv_sheets = sheets
            add_logs(f"CSV Sheets:- {csv_sheets}")

        for sheet in csv_sheets:
            if sheet not in xl_sheets:
                err = f"Did not find {sheet} in {excel}"
                add_logs(err)
                continue

            msg = f"Converting {sheet} from {excel} to CSV"
            add_logs(msg)

            output_file, sheet_name = write_to_csv(session, xl, file_stg, excel, sheet, export_path, len(csv_sheets))
            add_logs(f"Values returned from write_to_csv.")
            add_logs(f"Sheet Name:- {sheet_name}")
            add_logs(f"Output File:- {output_file}")

            if isinstance(output_file, str) and not output_file.endswith("csv"):
                return output_file, sheet_name

            if isinstance(output_file, list):
                output_files.extend(output_file)
            if isinstance(sheet_name, list):
                sheet_names.extend(sheet_name)

            if isinstance(sheet_name, str):
                sheet_names.append(sheet_name)
            if isinstance(output_file, str):
                output_files.append(output_file)

        add_logs(f"Finished converting {excel} to CSV(s).")
        add_logs(f"Sheet Names:- {sheet_names}")
        add_logs(f"Output Files:- {output_files}")
        return output_files, sheet_names

def get_csv_nm(session,excel,sheets,count):
    add_logs(f"Starting process to creating the CSV file name(s)")
    file_nm = excel.split("/")[-1]
    xl_nm = ".".join(file_nm.split(".")[:-1])
    if count > 1:
        msg = f"Creating {count} csv files based on the number of sheets provided"
        add_logs(msg)
        sheet = sheets.replace(" ", "_") if isinstance(sheets, str) else str(sheets)
        return f"{xl_nm}_{sheet}.csv"
    elif count == 1:
        msg = f"Creating {count} csv file based on the number of sheets provided"
        add_logs(msg)
        return f"{xl_nm}.csv"
    else:
        err = "Could not determine number of csv files to write due to error counting number of sheets"
        add_logs(f"ERROR:- {err}")
        return logs

def process_sheet(session,excel,excel_df, sheet_name, export_path, count):
    add_logs(f"Started processing sheet {sheet_name} from {excel} to csv")

    csv_nm = get_csv_nm(session, excel, sheet_name, count)
    tmp_path = f"/tmp/{csv_nm}"

    add_logs(f"excel_df:- {excel_df.head().to_dict(orient='records')}")
    if excel_df is None:
        add_logs(f"Empty Dataframe found.")
        add_logs(f"excel_df:- {excel_df.head().to_dict(orient='records')}")
        excel_df = pd.DataFrame()
        add_logs(f"Empty Dataframe found.")
        add_logs(f"excel_df:- {excel_df.head().to_dict(orient='records')}")
        excel_count = 0
        add_logs(f"Excel count:- {excel_count}")


    excel_count = len(excel_df.columns)
    add_logs(f"Excel count:- {excel_count}")

    if not excel_df.empty:
        excel_df.columns = [str(c).replace("\n", " ") for c in excel_df.columns]
        add_logs(f"Excel_DF before stripping $METADATA$ columns 1:- {excel_df.head().to_dict(orient='records')}")
        excel_df = excel_df.loc[:,~excel_df.columns.str.startswith("$METADATA$")]
        add_logs(f"Excel_DF after stripping $METADATA$ columns 2:- {excel_df.head().to_dict(orient='records')}")
        excel_count = len(excel_df.columns)
        add_logs(f"Excel count:- {excel_count}")

    try:
        add_logs(f"Writing CSV for sheet {sheet_name}")

        excel_df.to_csv(tmp_path, mode="w", encoding="utf-8", index=False, header=False, quoting=csv.QUOTE_ALL)

        try:
            with open(tmp_path, "r", encoding="utf-8") as f:
                first_line = f.readline().strip()
            
            if not first_line:
                csv_count = 0
            else:
                csv_reader = csv.reader([first_line])
                csv_count = len(next(csv_reader))
            add_logs("Counts gathered from excel and csv file")
            add_logs(f"Count of columns from excel file:- {excel_count}")
            add_logs(f"Count of columns from csv file:- {csv_count}")
        
            if excel_count != csv_count:
                return failed, "Error occurred while converting Excel file to CSV File as column counts do not match."
            
        except Exception as e:
            err = f"Error occurred while trying to get counts:- {str(e)}"
            add_logs(err)
            return failed, err

    except Exception as e:
        err = f"Error writing CSV for {excel} sheet {sheet_name}: {str(e)}"
        add_logs(err)
        return failed, err

    try:
        session.file.put(f"file:///{tmp_path}",export_path,auto_compress=False)
        add_logs(f"Successfully wrote CSV for {sheet_name} from {excel}")
        return csv_nm, sheet_name
    except Exception as e:
        err = f"Error while writing CSV for {excel} sheet {sheet_name} to stage {export_path}: {str(e)}"
        add_logs(err)
        return failed, err

def write_to_csv(session, file, file_stg, excel, sheet, export_path,count):
    # Function to read an excel worksheet and write it to csv file in the provided export path
    add_logs(f"Starting process to write sheet(s) from excel file {excel} to csv")

    if sheet is None:
        # For all sheets to be written
        excel_df = pd.read_excel(file, sheet_name=sheet, dtype=object, header=None, keep_default_na=False)
        excel_df.columns = [f"DUMMY_{i+1}" for i in range(len(excel_df.columns))]


        sheet_names = []
        output_files = []

        for sheet_name, df in excel_df.items():
            sheet_name_clean = sheet_name.replace(" ", "_")
            result = process_sheet(session,excel,df, sheet_name_clean, export_path, count)

            if isinstance(result, tuple):
                csv_nm, sheet_name_clean = result
                if csv_nm == failed:
                    return sheet_name_clean, None
                else:
                    output_files.append(csv_nm)
                    sheet_names.append(sheet_name_clean)
                    add_logs(f"Output file within write to csv package:- {csv_nm}")
            elif isinstance(result,str):
                err = "Stopped processing {excel} due to {sheet_name_clean} being empty. The following sheet(s) have been written:- {'None' if not sheet_names else ' '.join([str(name) for name in sheet_names])}"
                add_logs(err)
                return result, None

        add_logs(f"Items being returned from write to csv:- Output Files:- {output_files} Sheet Names:- {sheet_names}")
        return output_files, sheet_names
    else:
        # For a specific sheet to be written
        sheet_name_clean = sheet.replace(" ", "_")
        excel_df = pd.read_excel(file, sheet_name=sheet, dtype=object, header=None, keep_default_na=False)
        excel_df.columns = [f"DUMMY_{i+1}" for i in range(len(excel_df.columns))]

        result = process_sheet(session,excel,excel_df, sheet_name_clean, export_path, count)

        if isinstance(result, tuple):
            return result[0], result[1]
        else:
            err = f"Did not process {sheet_name_clean} from excel {excel} due to the sheet being empty. No csv file has been written."
            add_logs(err)
            return result, None

def get_excels(session,file_name_list):
    add_logs("Started parsing stage for excel files")
    excel_df = session.create_dataframe([[x] for x in file_name_list], schema=["NAME"]).to_pandas()
																						 
                       
                     
                                                                                         
    add_logs("Finished parsing stage for excel files")
    err = "Found excels within the stage"
    add_logs(err)
    return excel_df


def parse_sheets(session,sheet_input: str, excel_file):
    add_logs("Parsing Sheets Input")
    try:
        if not sheet_input:
            add_logs(f"Did not find any sheet provided from input. Reading the first sheet only.")
            return excel_file.sheet_names[0]

        sheet_input = sheet_input.strip()

        if sheet_input.upper() == "ALL":
            add_logs(f"Reading all sheets.")
            return None

        if sheet_input.startswith("[") and sheet_input.endswith("]"):
            sheets = sheet_input.strip("[]").replace("''", "").split(",")
            add_logs(f"Multiple sheets detected. Reading the following sheets:- {[s.strip() for s in sheets if s.strip()]}")
            return [s.strip() for s in sheets if s.strip()]

        if "," in sheet_input:
            sheets = [s.strip() for s in sheet_input.split(",") if s.strip()]
            add_logs(f"Multiple sheets detected. Reading the following sheets:- {sheets}")
            return sheets
        add_logs(f"Single sheet detected. Reading the following sheet:- {sheet_input.strip()}")
        return sheet_input.strip()

    except Exception as e:
        add_logs(f"Error occurred while parsing the sheets input:- {sheet_input}")
        return e, logs



def main(session: snowpark.Session, file_name_list: list, input_path: str, sheet_input:str,export_path:str, passed_logs:list):
    pd.set_option("display.max_columns", None)

    global logs
    logs = passed_logs
    add_logs(f"Started Excel to CSV Package")
    output_files = []
    sheet_names = []
    excel_results = []
    processed_excel = []
    processed_csv = []
    input_stg, excel_path = input_path.split("/", maxsplit=1)

    export_path = export_path if export_path.endswith("/") else f"{export_path}/"
    export_path = export_path if export_path.startswith("@") else f"@{export_path}"
    
    try:
        file_names = get_excels(session,file_name_list)
    except:
        err = f"Could not gather excels from input path provided:- {input_path}"
        add_logs(err)
        return [failed,err,None,None,logs]

    if isinstance(file_names,str):
        err = "Exiting application due to not finding any files in location provided."
        add_logs(err)
        return [failed,err,None,None,logs]
    
    
        
    add_logs(f"Starting to gather sheets to convert into csv")
    try:
        for i, v in file_names["NAME"].items():
            excel_name = v
            try:
                file_stg = get_scoped_url(session, input_stg, excel_path+v)
                
                try:
                    add_logs(f"Loading excel using variables:-")
                    add_logs(f"File Stage: {file_stg}")
                    add_logs(f"Excel: {excel_name}")
                    excel_file = load_excel(file_stg, excel_name)
                    add_logs(f"Excel loaded:- {excel_file}")
                except Exception as e:
                    err = f"Error while reading in excel file {excel_name} into csv file:- {str(e)}"
                    add_logs(err)
                    excel_results.append({
                        "excel": excel_name,
                        "csv_name": None,
                        "status": "FAILED",
                        "err": err
                    })
                    return [failed,err,None,processed_excel,logs]
                if isinstance(excel_file,str):
                    err = excel_file
                    add_logs(err)
                    excel_results.append({
                        "excel": excel_name,
                        "csv_name": None,
                        "status": "FAILED",
                        "err": err
                    })
                    return [failed,err,None,processed_excel,logs]
                excel_df = excel_file.parse(keep_default_na=False, dtype=str)
                add_logs(f"Excel dataframe:- {excel_df.head().to_dict(orient='records')}")
                sheets = parse_sheets(session,sheet_input,excel_file)
                add_logs(f"Finished gathering sheets")
                output_file, sheet_name = convert_to_csv(session, file_stg, v, sheets, export_path)
                if output_file == "FAILED":
                    err = f"Could not convert to csv due to error: {sheet_name}"
                    add_logs(err)
                    excel_results.append({
                        "excel": excel_name,
                        "csv_name": None,
                        "status": failed,
                        "err": err
                    })
                    return [failed,err,None,processed_excel,logs]
                output_files.extend(output_file)
                sheet_names.extend(sheet_name)
                add_logs(f"Output files gathered while trying to convert excel {excel_name} to csv:- {output_files}")
                add_logs(f"Sheet Names gathered while trying to convert excel {excel_name} to csv:- {sheet_names}")
                for csv, sheet in zip_longest(output_file, sheet_name, fillvalue=None):
                    excel_results.append({
                        "excel": excel_name,
                        "csv_name": csv,
                        "status": success,
                        "err": None
                    })
                    processed_csv.append(csv)
                processed_excel.append(excel_name)
																		 
                add_logs(f"Successfully converted Excel file {excel_name} into csv file {output_file}")
                add_logs(f"Current Excel Results:- {excel_results}")
            except Exception as e:
                err = f"Error while converting excel file {excel_name} into csv file:- {str(e)}"
                add_logs(err)
                excel_results.append({
                    "excel": excel_name,
                    "csv_name": None,
                    "status": "FAILED",
                    "err": err
                })
                return [failed,err,None,processed_excel,logs]
    except Exception as e:
        err = f"Could not convert the excel file(s) to csv due to error:- {str(e)}"
        add_logs(err)
        return [failed,err,None,None,logs]
    
    return [success,None,processed_csv,processed_excel,logs]