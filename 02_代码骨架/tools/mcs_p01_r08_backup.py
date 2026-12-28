"""R08 read-only Edge installation backup. Never installs, stops processes or reads User Data."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import winreg

EXPECTED_EXE="a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd"
GUID="{56EB18F8-B008-4CBD-B6D2-8C97FE7E9062}"

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")

def registry_snapshot():
    result=[]
    paths=[r"SOFTWARE\Policies\Microsoft\EdgeUpdate",r"SOFTWARE\Policies\Microsoft\Edge",
        "SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\"+GUID,
        "SOFTWARE\\Microsoft\\EdgeUpdate\\ClientState\\"+GUID,
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Microsoft Edge"]
    def read_key(root,path,view):
        with winreg.OpenKey(root,path,0,winreg.KEY_READ|view) as key:
            values={};subkeys=[];i=0
            while True:
                try:name,value,kind=winreg.EnumValue(key,i)
                except OSError as e:
                    if e.winerror==259:break
                    raise
                values[name]={"kind":kind,"value":base64.b64encode(value).decode() if isinstance(value,bytes) else value,"binary_base64":isinstance(value,bytes)};i+=1
            i=0
            while True:
                try:subkeys.append(winreg.EnumKey(key,i));i+=1
                except OSError as e:
                    if e.winerror==259:break
                    raise
            return {"values":values,"subkeys":{s:read_key(root,path+"\\"+s,view) for s in sorted(subkeys)}}
    for label,root in (("HKLM",winreg.HKEY_LOCAL_MACHINE),("HKCU",winreg.HKEY_CURRENT_USER)):
        for bits,view in ((64,winreg.KEY_WOW64_64KEY),(32,winreg.KEY_WOW64_32KEY)):
            for path in paths:
                if label=="HKCU" and "Policies" not in path:continue
                row={"root":label,"view":bits,"path":path}
                try:row.update(exists=True,data=read_key(root,path,view))
                except FileNotFoundError:row["exists"]=False
                except OSError as e:row["error"]=str(e)
                result.append(row)
    return result

def inventory(root):
    rows=[];dirs=[]
    def visit(folder):
        for p in sorted(folder.iterdir()):
            info=p.lstat();rel=p.relative_to(root).as_posix()
            if p.name.casefold()=="user data":raise ValueError("USER_DATA_IN_SOURCE_SCOPE_REJECTED")
            if stat.S_ISLNK(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("REPARSE_POINT_REJECTED: "+rel)
            if p.is_dir():dirs.append(rel);visit(p)
            elif p.is_file():rows.append({"path":rel,"bytes":info.st_size,"mtime_ns":info.st_mtime_ns,"attributes":info.st_file_attributes})
            else:raise ValueError("UNSUPPORTED_FILE_TYPE: "+rel)
    visit(root)
    return rows,dirs

def run(args):
    source=args.source.resolve();out=args.evidence.resolve();target=out/"backup/EdgeApplication"
    if not source.is_dir() or out.is_relative_to(source) or target.exists():raise ValueError("INVALID_SOURCE_OR_NEW_TARGET_REQUIRED")
    if digest(source/"msedge.exe")!=EXPECTED_EXE:raise ValueError("PRESTATE_EXE_SHA_DRIFT")
    initial=json.loads((out/"state_before/identity_browser.local.json").read_text(encoding="utf-8-sig"))
    if initial["file_version"]!="158.0.4370.61" or initial["signature"]!="Valid":raise ValueError("PRESTATE_VERSION_OR_SIGNATURE_DRIFT")
    before_reg=registry_snapshot();save(out/"state_before/registry.local.json",before_reg)
    if any("error" in r for r in before_reg):raise ValueError("REGISTRY_BACKUP_UNREADABLE")
    rows,dirs=inventory(source);needed=sum(r["bytes"] for r in rows)
    if shutil.disk_usage(out).free<needed*1.1:raise ValueError("INSUFFICIENT_BACKUP_SPACE")
    save(out/"source_installation_inventory.json",{"files":rows,"directories":dirs,"bytes":needed})
    target.mkdir(parents=True)
    for d in dirs:(target/d).mkdir(parents=True,exist_ok=True)
    manifest=[];errors=[]
    for row in rows:
        src=source/row["path"];dst=target/row["path"]
        try:
            pre=digest(src)
            with src.open("rb") as reader,dst.open("xb") as writer:shutil.copyfileobj(reader,writer,1024*1024)
            shutil.copystat(src,dst)
            backup=digest(dst);post=digest(src)
            if not(pre==backup==post):raise ValueError("SOURCE_CHANGED_OR_BACKUP_MISMATCH")
            manifest.append(dict(row,source_sha256_before=pre,backup_sha256=backup,source_sha256_after=post))
        except (OSError,ValueError) as e:errors.append({"path":row["path"],"error":str(e)})
    after,after_dirs=inventory(source);backup_rows,backup_dirs=inventory(target)
    expected_names={r["path"] for r in rows};changes=[]
    if expected_names!={r["path"] for r in after}:changes.append("SOURCE_FILESET_CHANGED")
    if expected_names!={r["path"] for r in backup_rows}:changes.append("BACKUP_FILESET_INCOMPLETE")
    if set(dirs)!=set(after_dirs) or set(dirs)!=set(backup_dirs):changes.append("DIRECTORY_SET_CHANGED_OR_INCOMPLETE")
    for row in manifest:
        if digest(source/row["path"])!=row["backup_sha256"] or digest(target/row["path"])!=row["backup_sha256"]:
            changes.append(row["path"])
    after_reg=registry_snapshot();save(out/"state_after_registry.local.json",after_reg)
    if before_reg!=after_reg:changes.append("REGISTRY_STATE_CHANGED")
    save(out/"BACKUP_SHA256.json",manifest)
    result={"BACKUP_FILE_CONTENT_PASS":not errors and not changes,"files_expected":len(rows),"files_copied":len(manifest),"directories":len(dirs),"bytes":needed,"source":str(source),"backup":str(target),"registry_records":len(before_reg),"errors":errors,"changes":changes,"User_Data_read_or_copied":False,"processes_stopped":False,"installers_executed":False,"system_restore_point_created":False,"note":"Installation file backup and selected policy/install registry snapshot; not a full system image. ACL and installer validation are separate required gates."}
    save(out/"backup_content_result.json",result);return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",type=Path,required=True);p.add_argument("--evidence",type=Path,required=True)
    a=p.parse_args()
    try:print(json.dumps(run(a),ensure_ascii=True))
    except Exception as e:
        save(a.evidence/"BACKUP_BLOCKED.json",{"error_type":type(e).__name__,"reason":str(e),"BACKUP_PASS":"BLOCKED","installer_executed":False});raise
