--[[
LuCI - Video Downloader Controller
OpenWrt 影视下载管理界面
]]--

module("luci.controller.videodownload", package.seeall)

function index()
	entry({"admin", "services", "videodownload"}, firstchild(), _("影视下载"), 60).dependent = false
	entry({"admin", "services", "videodownload", "status"}, template("videodownload/status"), _("下载管理"), 1)
	entry({"admin", "services", "videodownload", "search"}, template("videodownload/search"), _("影视搜索"), 2)
	entry({"admin", "services", "videodownload", "config"}, template("videodownload/config"), _("设置"), 3)
	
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
	local uri = http.getenv("REQUEST_URI") or ""
	local path = uri:gsub("^/admin/services/videodownload/api", "")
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
		cmd = string.format(
			'curl -s -X POST -H "Content-Type: application/json" -d %s "%s"',
			luci.jsonc.stringify(body),
			url
		)
	else
		cmd = string.format('curl -s "%s"', url)
	end
	
	local result = util.exec(cmd)
	http.prepare_content("application/json")
	http.write(result)
end

function start_service()
	local http = require("luci.http")
	local util = require("luci.util")
	
	util.exec("/etc/init.d/videodownload enable && /etc/init.d/videodownload start")
	http.redirect(luci.dispatcher.build_url("admin", "services", "videodownload", "status"))
end

function stop_service()
	local http = require("luci.http")
	local util = require("luci.util")
	
	util.exec("/etc/init.d/videodownload stop")
	http.redirect(luci.dispatcher.build_url("admin", "services", "videodownload", "status"))
end
