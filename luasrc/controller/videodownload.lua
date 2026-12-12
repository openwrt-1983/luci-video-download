--[[
LuCI - Video Downloader Controller
OpenWrt 影视下载管理界面
]]--

module("luci.controller.videodownload", package.seeall)

function index()
	entry({"admin", "services", "videodownload"}, template("videodownload/htm"), _("影视下载"), 60).dependent = false
	
	-- API endpoints
	entry({"admin", "services", "videodownload", "api"}, call("api_handler")).leaf = true
	entry({"admin", "services", "videodownload", "start"}, call("start_service")).leaf = true
	entry({"admin", "services", "videodownload", "stop"}, call("stop_service")).leaf = true
end

-- 代理到Python后端的API
function api_handler()
	local http = require("luci.http")
	local util = require("luci.util")
	local uci = require("luci.model.uci").cursor()
	
	local port = uci:get("videodownload", "main", "api_port") or "8899"
	local host = "127.0.0.1"
	
	local method = http.getenv("REQUEST_METHOD") or "GET"
	-- uhttpd 下 REQUEST_URI 可能带 /cgi-bin/luci 前缀(如 /cgi-bin/luci/admin/services/videodownload/api/api/system)
	-- 也可能不带(如 /admin/services/videodownload/api/api/system), 两种都要能提取出 /api/xxx
	local uri = http.getenv("REQUEST_URI") or http.getenv("PATH_INFO") or ""
	local path = uri:match("/videodownload/api(.*)$") or ""
	local query = ""
	
	-- 提取查询参数
	local qpos = path:find("%?")
	if qpos then
		query = path:sub(qpos)
		path = path:sub(1, qpos - 1)
	end
	
	-- 读取POST body
	local body = ""
	if method == "POST" then
		local content_length = tonumber(http.getenv("CONTENT_LENGTH") or 0)
		if content_length and content_length > 0 then
			body = http.content()
		end
	end
	
	-- 构建URL
	local url = string.format("http://%s:%s%s%s", host, port, path, query)
	
	-- 发送请求
	local cmd
	if method == "POST" then
		-- 用 printf 避免 shell 转义问题
		local tmpfile = os.tmpname()
		local f = io.open(tmpfile, "w")
		f:write(body)
		f:close()
		-- 导入/下载等 POST 可能较慢(批量导入几十个源要写盘), 超时给 60 秒, 别用 10 秒误判"无响应"
		cmd = string.format(
			'curl -s --max-time 60 -X POST -H "Content-Type: application/json" -d @%s "%s"; rm -f %s',
			tmpfile, url, tmpfile
		)
	else
		-- 搜索要并发请求多个源, 慢源可能耗 40+ 秒; 30秒会误判"后端无响应"。
		-- 给 GET 充足超时(90秒), 与后端搜索耗时匹配。
		cmd = string.format('curl -s --max-time 90 "%s"', url)
	end

	local result = util.exec(cmd)
	if not result or result == "" then
		-- curl 返回空: 后端没监听 / 处理超时 / 崩了。带上诊断命令, 别只说"重启"
		result = '{"error":"后端无响应(连接失败或处理超时)。请先看日志: logread | grep video_downloader；再查进程: ps | grep video_downloader"}'
	end
	-- 封面代理 /api/image 返回的是二进制图片, Content-Type 不能一律 application/json,
	-- 否则浏览器收到 JSON 头就不渲染图片(表现为封面全无)。按 URL 后缀判断图片类型。
	local ctype = "application/json"
	if path == "/api/image" then
		ctype = "image/jpeg"
		local ql = (query or ""):lower()
		if ql:find("%.png") or ql:find("%%2epng") then ctype = "image/png"
		elseif ql:find("%.gif") or ql:find("%%2egif") then ctype = "image/gif"
		elseif ql:find("%.webp") or ql:find("%%2ewebp") then ctype = "image/webp" end
	end
	http.prepare_content(ctype)
	http.write(result)
end

function start_service()
	local http = require("luci.http")
	local util = require("luci.util")
	
	util.exec("/etc/init.d/videodownload enable && /etc/init.d/videodownload start")
	http.redirect(luci.dispatcher.build_url("admin", "services", "videodownload"))
end

function stop_service()
	local http = require("luci.http")
	local util = require("luci.util")
	
	util.exec("/etc/init.d/videodownload stop")
	http.redirect(luci.dispatcher.build_url("admin", "services", "videodownload"))
end
