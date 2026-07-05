!macro customInstall
  ; Check for Python installation
  ReadRegStr $0 HKLM "Software\Python\PythonCore\3.10\InstallPath" ""
  ${If} $0 == ""
    ReadRegStr $0 HKLM "Software\Python\PythonCore\3.11\InstallPath" ""
  ${EndIf}
  ${If} $0 == ""
    ReadRegStr $0 HKLM "Software\Python\PythonCore\3.12\InstallPath" ""
  ${EndIf}
  ${If} $0 == ""
    ReadRegStr $0 HKCU "Software\Python\PythonCore\3.10\InstallPath" ""
  ${EndIf}
  ${If} $0 == ""
    ReadRegStr $0 HKCU "Software\Python\PythonCore\3.11\InstallPath" ""
  ${EndIf}
  ${If} $0 == ""
    ReadRegStr $0 HKCU "Software\Python\PythonCore\3.12\InstallPath" ""
  ${EndIf}

  ${If} $0 == ""
    MessageBox MB_YESNO|MB_ICONQUESTION \
      "未检测到Python 3.10+环境。$\n$\n部分功能（文件解析、知识库检索）需要Python后端支持。$\n$\n是否继续安装？（您可以在安装后手动配置Python环境）" \
      IDYES continue IDNO abort
    GoTo continue
  ${EndIf}

  continue:
    ; Create data directories
    CreateDirectory "$APPDATA\ai-ee-copilot"
    CreateDirectory "$APPDATA\ai-ee-copilot\uploads"
    CreateDirectory "$APPDATA\ai-ee-copilot\knowledge_base"
    CreateDirectory "$APPDATA\ai-ee-copilot\chroma_db"
    CreateDirectory "$APPDATA\ai-ee-copilot\exports"

  abort:
!macroend

!macro customUninstall
  MessageBox MB_YESNO|MB_ICONQUESTION \
    "是否同时删除用户数据（会话记录、上传文件、知识库）？" \
    IDYES removeData IDNO keepData

  removeData:
    RMDir /r "$APPDATA\ai-ee-copilot"
  keepData:
!macroend
