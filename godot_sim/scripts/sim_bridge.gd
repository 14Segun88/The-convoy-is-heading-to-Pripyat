class_name SimBridge
extends Node

## Lightweight NDJSON TCP bridge on 127.0.0.1 for Python drone_ai control, telemetry, and camera frames.
signal client_status_changed(connected: bool)

var listen_port: int = 19850
var _server: TCPServer = null
var _client: StreamPeerTCP = null
var _rx_buf: String = ""
var _connected: bool = false
var _handler: Callable = Callable()


func start_bridge(port: int, message_handler: Callable) -> void:
	listen_port = port
	_handler = message_handler
	_server = TCPServer.new()
	var err := _server.listen(listen_port, "127.0.0.1")
	if err != OK:
		push_error("SimBridge failed to listen on 127.0.0.1:%d (err=%d)" % [listen_port, err])
		return
	print("[SimBridge] Listening on tcp://127.0.0.1:%d" % listen_port)


func is_client_connected() -> bool:
	return _connected


func poll_bridge() -> void:
	if _server == null:
		return

	if _server.is_connection_available():
		var incoming := _server.take_connection()
		if incoming != null:
			incoming.set_no_delay(true)
			if _client != null:
				_client.disconnect_from_host()
			_client = incoming
			_rx_buf = ""
			_set_connected(true)
			print("[SimBridge] Python client connected.")

	if _client == null:
		return

	_client.poll()
	var status := _client.get_status()
	if status == StreamPeerTCP.STATUS_NONE or status == StreamPeerTCP.STATUS_ERROR:
		_client = null
		_rx_buf = ""
		_set_connected(false)
		print("[SimBridge] Python client disconnected.")
		return
	if status != StreamPeerTCP.STATUS_CONNECTED:
		return

	var avail := _client.get_available_bytes()
	if avail <= 0:
		return
	var raw := _client.get_data(avail)
	if raw.size() < 2 or int(raw[0]) != OK:
		return
	var chunk: PackedByteArray = raw[1]
	_rx_buf += chunk.get_string_from_utf8()

	while true:
		var nl := _rx_buf.find("\n")
		if nl < 0:
			break
		var line := _rx_buf.substr(0, nl).strip_edges()
		_rx_buf = _rx_buf.substr(nl + 1)
		if line.is_empty():
			continue
		var parsed = JSON.parse_string(line)
		var reply: Dictionary = {}
		if parsed is Dictionary and _handler.is_valid():
			reply = _handler.call(parsed)
		else:
			reply = {"ok": false, "error": "invalid_json"}
		var out_str := JSON.stringify(reply) + "\n"
		_client.put_data(out_str.to_utf8_buffer())


func _set_connected(val: bool) -> void:
	if _connected != val:
		_connected = val
		client_status_changed.emit(_connected)


func _exit_tree() -> void:
	if _client != null:
		_client.disconnect_from_host()
		_client = null
	if _server != null:
		_server.stop()
		_server = null
