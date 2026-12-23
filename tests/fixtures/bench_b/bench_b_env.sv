// Bench B's agents and env: a DMA engine modelled in SV (no RTL), written
// through a parameterised register bus agent and paced by a handshake agent.
// The env checks every transfer the engine is given; its error ids are
// DMA_CHECK (an illegal or unfinished transfer) and DMA_DATA (wrong data).
`include "uvm_macros.svh"

interface bench_b_clk_if(input bit clk);
endinterface

// The bus agent, in a package of its own as a reused VIP would be.
package bench_b_bus_pkg;
  import uvm_pkg::*;

  class bus_item #(int AW = 32, int DW = 32) extends uvm_sequence_item;
    rand bit          we;
    rand bit [AW-1:0] adr;
    rand bit [DW-1:0] dat;
    `uvm_object_param_utils(bus_item #(AW, DW))
    function new(string name = "bus_item"); super.new(name); endfunction
  endclass

  class bus_driver #(int AW = 32, int DW = 32) extends uvm_driver #(bus_item #(AW, DW));
    `uvm_component_param_utils(bus_driver #(AW, DW))
    uvm_blocking_transport_port #(bus_item #(AW, DW), bus_item #(AW, DW)) target;
    virtual bench_b_clk_if vif;
    function new(string name, uvm_component parent);
      super.new(name, parent);
      target = new("target", this);
    endfunction
    task run_phase(uvm_phase phase);
      bus_item #(AW, DW) rs;
      forever begin
        seq_item_port.get_next_item(req);
        @(posedge vif.clk);
        target.transport(req, rs);
        req.dat = rs.dat;
        seq_item_port.item_done();
      end
    endtask
  endclass

  class bus_agent #(int AW = 32, int DW = 32) extends uvm_agent;
    `uvm_component_param_utils(bus_agent #(AW, DW))
    uvm_sequencer #(bus_item #(AW, DW)) m_seqr;
    bus_driver #(AW, DW)                m_drv;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      m_seqr = uvm_sequencer #(bus_item #(AW, DW))::type_id::create("m_seqr", this);
      m_drv = bus_driver #(AW, DW)::type_id::create("m_drv", this);
      if (!uvm_config_db #(virtual bench_b_clk_if)::get(this, "", "vif", m_drv.vif))
        `uvm_fatal("BUS", "no 'vif' in config_db")
    endfunction
    function void connect_phase(uvm_phase phase);
      m_drv.seq_item_port.connect(m_seqr.seq_item_export);
    endfunction
  endclass
endpackage

package bench_b_env_pkg;
  import uvm_pkg::*;
  import bench_b_bus_pkg::*;
  import bench_b_ral_pkg::*;

  localparam int unsigned MEM_BYTES = 'h1000;
  typedef bus_item #(32, 32)  reg_item;
  typedef bus_agent #(32, 32) reg_agent;

  // What the bench knows of the design's configuration (uvm_config_db).
  class dma_cfg extends uvm_object;
    `uvm_object_utils(dma_cfg)
    int unsigned ch_count = 4;   // channels the design has
    function new(string name = "dma_cfg"); super.new(name); endfunction
    // Only channels 2 and up may use the priorities above 3.
    static function bit [2:0] safe_prio(int unsigned ch, bit [2:0] prio);
      return (ch < 2) ? (prio & 3'd3) : prio;
    endfunction
  endclass

  class reg_adapter extends uvm_reg_adapter;
    `uvm_object_utils(reg_adapter)
    function new(string name = "reg_adapter"); super.new(name); endfunction
    virtual function uvm_sequence_item reg2bus(const ref uvm_reg_bus_op rw);
      reg_item it = reg_item::type_id::create("it");
      it.we  = (rw.kind == UVM_WRITE);
      it.adr = rw.addr[31:0];
      it.dat = rw.data[31:0];
      return it;
    endfunction
    virtual function void bus2reg(uvm_sequence_item bus_item, ref uvm_reg_bus_op rw);
      reg_item it;
      if (!$cast(it, bus_item)) `uvm_fatal("ADAPT", "not a bus item")
      rw.kind   = it.we ? UVM_WRITE : UVM_READ;
      rw.addr   = it.adr;
      rw.data   = it.dat;
      rw.status = UVM_IS_OK;
    endfunction
  endclass

  // One finished transfer, as the engine did it.
  class dma_event extends uvm_object;
    `uvm_object_utils(dma_event)
    int unsigned ch, words;
    bit [31:0]   src, dst;
    bit [2:0]    prio;
    bit          hs;
    function new(string name = "dma_event"); super.new(name); endfunction
  endclass

  // The engine: registers, memory, and one copying thread per channel that
  // moves a word a clock, or a word per handshake request.
  class dma_model extends uvm_component;
    `uvm_component_utils(dma_model)
    uvm_blocking_transport_imp #(reg_item, reg_item, dma_model) bus;
    uvm_analysis_port #(dma_event) ap_start, ap_done;
    virtual bench_b_clk_if vif;
    bit [31:0]   mem[int unsigned];   // by word address
    bit [31:0]   int_msk;
    bit [3:0]    int_src, busy, done;
    bit [31:0]   csr[4], sz[4], src[4], dst[4];
    int unsigned credit[4];

    function new(string name, uvm_component parent);
      super.new(name, parent);
      bus = new("bus", this);
      ap_start = new("ap_start", this);
      ap_done = new("ap_done", this);
    endfunction
    function bit irq();
      return |(int_src & int_msk[3:0]);
    endfunction
    function void request(int unsigned ch);
      credit[ch]++;
    endfunction

    task transport(reg_item req, output reg_item rsp);
      int unsigned ch = (req.adr - 'h20) >> 4;
      rsp = req;
      if (req.adr == 0) begin
        if (req.we) int_msk = req.dat; else rsp.dat = int_msk;
      end else if (req.adr == 4) begin
        if (!req.we) rsp.dat = 32'(int_src);
      end else if (req.adr >= 'h20 && ch < 4) case (req.adr[3:2])
        0: if (req.we) begin
             if (req.dat[0] && busy[ch])
               `uvm_error("DMA_CHECK", $sformatf("ch%0d started while busy", ch))
             else begin
               csr[ch] = req.dat;
               if (req.dat[0]) launch(ch);
             end
           end else begin
             rsp.dat = {23'd0, done[ch], 1'b0, csr[ch][6:4], 1'b0, csr[ch][2:1], busy[ch]};
             done[ch] = 0;
             int_src[ch] = 0;
           end
        1: if (req.we) sz[ch]  = req.dat; else rsp.dat = sz[ch];
        2: if (req.we) src[ch] = req.dat; else rsp.dat = src[ch];
        3: if (req.we) dst[ch] = req.dat; else rsp.dat = dst[ch];
      endcase
    endtask

    function void launch(int unsigned ch);
      dma_event ev = dma_event::type_id::create("ev");
      ev.ch = ch;
      ev.words = sz[ch];
      ev.src = src[ch];
      ev.dst = dst[ch];
      ev.hs = csr[ch][1];
      ev.prio = csr[ch][6:4];
      busy[ch] = 1;
      credit[ch] = 0;
      ap_start.write(ev);
      fork
        move_words(ev);
      join_none
    endfunction

    task move_words(dma_event ev);
      for (int unsigned i = 0; i < ev.words; i++) begin
        do @(posedge vif.clk); while (ev.hs && credit[ev.ch] == 0);
        if (ev.hs) credit[ev.ch]--;
        mem[ev.dst / 4 + i] = mem[ev.src / 4 + i];
      end
      busy[ev.ch] = 0;
      done[ev.ch] = 1;
      if (csr[ev.ch][2]) int_src[ev.ch] = 1;
      ap_done.write(ev);
    endtask
  endclass

  // Checks each transfer against the design's rules when it starts, and the
  // memory when it is done. Prints one DMA_XFER line per transfer.
  `uvm_analysis_imp_decl(_start)
  `uvm_analysis_imp_decl(_done)
  class dma_scoreboard extends uvm_component;
    `uvm_component_utils(dma_scoreboard)
    uvm_analysis_imp_start #(dma_event, dma_scoreboard) start_imp;
    uvm_analysis_imp_done #(dma_event, dma_scoreboard)  done_imp;
    dma_model    dut;
    dma_cfg      cfg;
    int unsigned n_start, n_done, n_running, max_running;
    protected bit [31:0] m_exp[4][$];

    function new(string name, uvm_component parent);
      super.new(name, parent);
      start_imp = new("start_imp", this);
      done_imp = new("done_imp", this);
    endfunction
    function void write_start(dma_event ev);
      string bad;
      n_start++;
      n_running++;
      if (n_running > max_running) max_running = n_running;
      if (ev.ch >= cfg.ch_count)               bad = "no such channel";
      else if (!(ev.words inside {[1:16]}))    bad = "size not in [1:16]";
      else if (ev.src[1:0] != 0 || ev.dst[1:0] != 0) bad = "address not aligned";
      else if (ev.src + 4 * ev.words > MEM_BYTES || ev.dst + 4 * ev.words > MEM_BYTES)
        bad = "outside the memory";
      else if (ev.src < ev.dst + 4 * ev.words && ev.dst < ev.src + 4 * ev.words)
        bad = "source and destination overlap";
      else if (dma_cfg::safe_prio(ev.ch, ev.prio) != ev.prio) bad = "priority";
      `uvm_info("DMA_XFER", $sformatf("ch=%0d src='h%0h dst='h%0h words=%0d prio=%0d hs=%0d",
                ev.ch, ev.src, ev.dst, ev.words, ev.prio, ev.hs), UVM_LOW)
      if (bad != "") `uvm_error("DMA_CHECK", $sformatf("ch%0d: %s", ev.ch, bad))
      m_exp[ev.ch].delete();
      for (int unsigned i = 0; i < ev.words; i++)
        m_exp[ev.ch].push_back(dut.mem[ev.src / 4 + i]);
    endfunction
    function void write_done(dma_event ev);
      n_done++;
      n_running--;
      foreach (m_exp[ev.ch][i])
        if (dut.mem[ev.dst / 4 + i] !== m_exp[ev.ch][i])
          `uvm_error("DMA_DATA", $sformatf("ch%0d word %0d: %h, expected %h", ev.ch, i,
                     dut.mem[ev.dst / 4 + i], m_exp[ev.ch][i]))
    endfunction
    function void check_phase(uvm_phase phase);
      if (n_running != 0)
        `uvm_error("DMA_CHECK", $sformatf("%0d transfers not finished", n_running))
    endfunction
    function void report_phase(uvm_phase phase);
      `uvm_info("DMA_COUNT", $sformatf("%0d transfers checked, at most %0d at once",
                n_done, max_running), UVM_NONE)
    endfunction
  endclass

  // The handshake agent: each item is one request of a channel's peripheral.
  class hs_item extends uvm_sequence_item;
    rand bit [1:0]    ch;
    rand int unsigned delay;
    constraint c_delay { delay <= 20; }
    `uvm_object_utils(hs_item)
    function new(string name = "hs_item"); super.new(name); endfunction
  endclass

  class hs_sequencer extends uvm_sequencer #(hs_item);
    `uvm_component_utils(hs_sequencer)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass

  class hs_driver extends uvm_driver #(hs_item);
    `uvm_component_utils(hs_driver)
    dma_model dut;
    int unsigned n_req;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    task run_phase(uvm_phase phase);
      forever begin
        seq_item_port.get_next_item(req);
        repeat (req.delay) @(posedge dut.vif.clk);
        `uvm_info("HS_ITEM", $sformatf("ch=%0d delay=%0d", req.ch, req.delay), UVM_LOW)
        dut.request(req.ch);
        n_req++;
        seq_item_port.item_done();
      end
    endtask
  endclass

  class hs_agent extends uvm_agent;
    `uvm_component_utils(hs_agent)
    hs_sequencer m_seqr;
    hs_driver    m_drv;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      m_seqr = hs_sequencer::type_id::create("m_seqr", this);
      m_drv = hs_driver::type_id::create("m_drv", this);
    endfunction
    function void connect_phase(uvm_phase phase);
      m_drv.seq_item_port.connect(m_seqr.seq_item_export);
    endfunction
  endclass

  // Requests for one channel: the knobs are plain fields with defaults.
  typedef enum bit [1:0] {GAP_NONE, GAP_RANDOM, GAP_LONGEST} gap_e;

  class hs_req_seq extends uvm_sequence #(hs_item);
    `uvm_object_utils(hs_req_seq)
    int unsigned            ch;
    int unsigned            n_req   = 1;
    int unsigned            gap_max = 4;
    gap_e                   gap     = GAP_RANDOM;  // between requests
    protected rand bit [1:0] m_skew;   // extra clocks before the first request
    int unsigned            n_sent;
    function new(string name = "hs_req_seq"); super.new(name); endfunction
    task body();
      for (int unsigned i = 0; i < n_req; i++) begin
        hs_item it = hs_item::type_id::create("it");
        start_item(it);
        if (!it.randomize() with { ch == local::ch;
                                   delay <= gap_max + (i == 0 ? m_skew : 0); })
          `uvm_fatal("HS", "item randomize failed")
        case (gap)
          GAP_NONE:    it.delay = 0;
          GAP_LONGEST: it.delay = gap_max;
          default: ;
        endcase
        finish_item(it);
        n_sent = i + 1;
      end
    endtask
  endclass

  // One per direction, created in a loop: counts the words that go
  // from the lower to the upper half of the memory, or back.
  class dir_monitor extends uvm_subscriber #(dma_event);
    `uvm_component_utils(dir_monitor)
    bit          up;
    int unsigned n_words;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void write(dma_event t);
      if (up == (t.src < t.dst)) n_words += t.words;
    endfunction
  endclass

  class dma_env extends uvm_env;
    `uvm_component_utils(dma_env)
    reg_agent      m_host;
    hs_agent       m_hs;
    dma_model      m_dma;
    dma_scoreboard m_sb;
    dir_monitor    m_dir[2];
    dma_regs       regs;
    dma_cfg        cfg;
    virtual bench_b_clk_if vif;

    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      super.build_phase(phase);
      if (!uvm_config_db #(dma_cfg)::get(this, "", "cfg", cfg))
        `uvm_fatal("ENV", "no 'cfg' in config_db")
      if (!uvm_config_db #(virtual bench_b_clk_if)::get(this, "", "vif", vif))
        `uvm_fatal("ENV", "no 'vif' in config_db")
      m_host = reg_agent::type_id::create("m_host", this);
      m_hs = hs_agent::type_id::create("m_hs", this);
      m_dma = dma_model::type_id::create("m_dma", this);
      m_sb = dma_scoreboard::type_id::create("m_sb", this);
      foreach (m_dir[i]) begin
        m_dir[i] = dir_monitor::type_id::create($sformatf("m_dir%0d", i), this);
        m_dir[i].up = i[0];
      end
      regs = new("regs");
      regs.build();
      regs.lock_model();
    endfunction
    function void connect_phase(uvm_phase phase);
      reg_adapter adapter = reg_adapter::type_id::create("adapter");
      m_host.m_drv.target.connect(m_dma.bus);
      m_dma.ap_start.connect(m_sb.start_imp);
      m_dma.ap_done.connect(m_sb.done_imp);
      foreach (m_dir[i]) m_dma.ap_done.connect(m_dir[i].analysis_export);
      m_dma.vif = vif;
      m_hs.m_drv.dut = m_dma;
      m_sb.dut = m_dma;
      m_sb.cfg = cfg;
      regs.default_map.set_sequencer(m_host.m_seqr, adapter);
      regs.default_map.set_auto_predict(1);
    endfunction
  endclass
endpackage
