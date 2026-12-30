-- Loaded by the single line bin/install adds to the user's Rex configuration.
return function(root, rex_path, uv_path)
  local cli = root .. "/bin/rawr"
  local env = { UV = uv_path }

  local function call(operation, request)
    local result, err = rex.exec({ cli, operation }, {
      env = env,
      stdin = rex.json.encode(request),
      timeout = 24,
    })
    if not result then error(err, 0) end
    if result.timed_out then error("rawr timed out. Check Connect before retrying.", 0) end
    if not result.ok then error(result.stderr, 0) end
    return rex.json.decode(result.stdout)
  end

  local function prompt(action, args)
    if action == "connect" or action == "stop" then
      if args.name then return true end
      local items = call("choices", { action = action })
      if #items == 0 then error("No matching rawr runs.", 0) end
      local title = action == "connect" and "Connect to a run" or "Stop a run"
      args.name = rex.ui.pick{ title = title, items = items }
      return args.name ~= nil
    end

    args.gpu = args.gpu or rex.ui.pick{
      title = "Modal hardware",
      items = call("choices", { action = action }),
    }
    if not args.gpu then return false end
    if action == "run" and not args.command then
      args.command = rex.ui.input{ title = "Command to run on Modal", placeholder = "python -V" }
      return args.command ~= nil
    end
    return true
  end

  local function start_worker(request)
    -- A cold image build can outlive Rex's 30-second action deadline.
    local worker, err = rex.exec.start({ cli, "worker" }, {
      env = env,
      stdin = rex.json.encode(request),
      detach = true,
      stdout = false,
      stderr = false,
    })
    if worker then return end
    request.error = err
    call("launch-failed", request)
    error(err, 0)
  end

  local function run(action, ctx, args)
    if ctx.server then error("Start rawr actions from a local Rex session.", 0) end
    local interactive = ctx.origin == "palette" or ctx.origin == "key"
    if interactive and not prompt(action, args) then return end

    local request = {
      action = action,
      args = args,
      rex = rex_path,
      session = ctx.session_id,
      block = ctx.block_id,
    }
    local result = call("prepare", request)
    if result.start then
      request.id = result.id
      start_worker(request)
    end
    return { id = result.id, name = result.name }
  end

  local function register(rex_action, command, title, args)
    rex.action{
      name = rex_action,
      title = "rawr: " .. title,
      category = "rawr",
      args = args,
      run = function(ctx, values) return run(command, ctx, values) end,
    }
  end

  register("rawr_open_shell", "shell", "Open Shell", {
    name = "string?", gpu = "string?", minutes = "integer?", project = "string?",
  })
  register("rawr_run_command", "run", "Run Command", {
    name = "string?", gpu = "string?", minutes = "integer?", project = "string?", command = "string?",
  })
  register("rawr_connect", "connect", "Connect", { name = "string?" })
  register("rawr_stop", "stop", "Stop", { name = "string?" })
end
