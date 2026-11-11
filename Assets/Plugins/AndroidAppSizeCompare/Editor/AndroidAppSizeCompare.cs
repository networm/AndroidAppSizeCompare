using System;
using System.Diagnostics;
using System.IO;
using UnityEditor;
using UnityEngine;
using Debug = UnityEngine.Debug;

public static class AndroidAppSizeCompareLauncher
{
    private const string DialogTitle = "AndroidAppSizeCompare";
    private const string PyFileName = "AndroidAppSizeCompare.py";

    [MenuItem("Tools/Mobile/AndroidAppSizeCompare", false, -9950)]
    public static void Launch()
    {
        if (Application.platform != RuntimePlatform.WindowsEditor)
        {
            EditorUtility.DisplayDialog(DialogTitle, "仅支持在 Windows 版 Unity Editor 中启动。", "确定");
            return;
        }

        if (!TryResolveToolDirectory(out string toolDir, out string guiPath))
        {
            EditorUtility.DisplayDialog(
                DialogTitle,
                "缺少文件：\n" + guiPath + "\n\n请将本仓库置于工程根目录 AndroidAppSizeCompare，或 BatTools/AndroidAppSizeCompare。",
                "确定");
            return;
        }

        string pythonwPath = FindPythonwLauncher();
        if (string.IsNullOrEmpty(pythonwPath))
        {
            EditorUtility.DisplayDialog(
                DialogTitle,
                "未找到 pythonw。请安装带 tcl/tk 的 Python 3 后重试。",
                "确定");
            return;
        }

        try
        {
            var startInfo = new ProcessStartInfo
            {
                FileName = pythonwPath,
                Arguments = "\"" + guiPath + "\"",
                WorkingDirectory = toolDir,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            Process.Start(startInfo);
            Debug.Log("[AndroidAppSizeCompare] Started: " + pythonwPath + " \"" + guiPath + "\"");
        }
        catch (Exception ex)
        {
            EditorUtility.DisplayDialog(DialogTitle, "启动失败：\n" + ex.Message, "确定");
        }
    }

    private static bool TryResolveToolDirectory(out string toolDir, out string guiPath)
    {
        string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
        string[] candidates =
        {
            Path.Combine(projectRoot, "BatTools", "AndroidAppSizeCompare"),
            Path.Combine(projectRoot, "AndroidAppSizeCompare"),
        };

        foreach (string dir in candidates)
        {
            string path = Path.Combine(dir, PyFileName);
            if (File.Exists(path))
            {
                toolDir = dir;
                guiPath = path;
                return true;
            }
        }

        toolDir = candidates[0];
        guiPath = Path.Combine(toolDir, PyFileName);
        return false;
    }

    private static string FindPythonwLauncher()
    {
        string fromWhere = WhereFirstExecutable("pythonw");
        if (IsUsableLauncherPath(fromWhere))
        {
            return fromWhere;
        }

        fromWhere = WhereFirstExecutable("pyw");
        if (IsUsableLauncherPath(fromWhere))
        {
            return fromWhere;
        }

        string pythonPath = WhereFirstExecutable("python");
        if (!string.IsNullOrEmpty(pythonPath) && IsUsableLauncherPath(pythonPath))
        {
            string pythonwNextToPython = Path.Combine(Path.GetDirectoryName(pythonPath) ?? string.Empty, "pythonw.exe");
            if (File.Exists(pythonwNextToPython))
            {
                return pythonwNextToPython;
            }
        }

        return null;
    }

    private static string WhereFirstExecutable(string command)
    {
        try
        {
            var startInfo = new ProcessStartInfo
            {
                FileName = "where.exe",
                Arguments = command,
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true
            };
            using (Process process = Process.Start(startInfo))
            {
                if (process == null)
                {
                    return null;
                }

                string output = process.StandardOutput.ReadToEnd();
                process.WaitForExit();

                if (process.ExitCode != 0 || string.IsNullOrWhiteSpace(output))
                {
                    return null;
                }

                foreach (string line in output.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
                {
                    string path = line.Trim();
                    if (path.Length > 0)
                    {
                        return path;
                    }
                }
            }
        }
        catch (Exception ex)
        {
            Debug.LogWarning("[AndroidAppSizeCompare] where.exe failed for " + command + ": " + ex.Message);
        }

        return null;
    }

    private static bool IsUsableLauncherPath(string path)
    {
        if (string.IsNullOrEmpty(path))
        {
            return false;
        }

        if (path.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0)
        {
            return false;
        }

        return File.Exists(path);
    }
}
