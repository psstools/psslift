// The dual-port RAM's UVM bench: one agent per port, a scoreboard that
// checks every read against a model of the memory, the sequences psslift
// lifts, a virtual sequencer with virtual sequences, and the tests.
`include "uvm_macros.svh"
package dpram_tb_pkg;
  import uvm_pkg::*;

  // One access on one port. addr is a byte address; the RAM takes addr[9:2].
  class dpram_item extends uvm_sequence_item;
    rand bit        we;
    rand bit [9:0]  addr;
    rand bit [31:0] data;
    rand bit [3:0]  be;
    bit [31:0]      rdata;  // set by the monitor on a read
    string          port;   // "a" or "b", set by the monitor
    time            stamp;  // the clock edge the RAM took the access on
    `uvm_object_utils(dpram_item)
    function new(string name = "dpram_item"); super.new(name); endfunction
    constraint c_aligned { addr[1:0] == 0; }
    constraint c_be      { be != 0; }
    function string convert2string();
      return $sformatf("%s %s addr='h%03h data='h%08h be='h%0h rdata='h%08h",
                       port, we ? "WR" : "RD", addr, data, be, rdata);
    endfunction
  endclass

  class dpram_sequencer extends uvm_sequencer #(dpram_item);
    `uvm_component_utils(dpram_sequencer)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass

  // Drives one access per clock; en is low between items.
  class dpram_driver extends uvm_driver #(dpram_item);
    `uvm_component_utils(dpram_driver)
    virtual dpram_if vif;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      if (!uvm_config_db #(virtual dpram_if)::get(this, "", "vif", vif))
        `uvm_fatal("NOVIF", "no vif for the driver")
    endfunction
    task run_phase(uvm_phase phase);
      vif.en <= 0;
      forever begin
        seq_item_port.get_next_item(req);
        vif.en    <= 1;
        vif.we    <= req.we;
        vif.be    <= req.be;
        vif.addr  <= req.addr[9:2];
        vif.wdata <= req.data;
        @(posedge vif.clk);
        vif.en <= 0;
        seq_item_port.item_done();
      end
    endtask
  endclass

  // Publishes each access one clock after the RAM took it, with its read
  // data, stamped with the edge it was taken on.
  class dpram_monitor extends uvm_monitor;
    `uvm_component_utils(dpram_monitor)
    virtual dpram_if vif;
    string port;
    uvm_analysis_port #(dpram_item) ap;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      ap = new("ap", this);
      if (!uvm_config_db #(virtual dpram_if)::get(this, "", "vif", vif))
        `uvm_fatal("NOVIF", "no vif for the monitor")
    endfunction
    task run_phase(uvm_phase phase);
      dpram_item pending;
      forever begin
        @(posedge vif.clk);
        if (pending != null) begin
          pending.rdata = vif.rdata;
          ap.write(pending);
          pending = null;
        end
        if (vif.en === 1'b1) begin
          pending = dpram_item::type_id::create("mon_item");
          pending.port  = port;
          pending.we    = vif.we;
          pending.be    = vif.be;
          pending.addr  = {vif.addr, 2'b00};
          pending.data  = vif.wdata;
          pending.stamp = $time;
        end
      end
    endtask
  endclass

  class dpram_agent extends uvm_agent;
    `uvm_component_utils(dpram_agent)
    dpram_sequencer seqr;
    dpram_driver    drv;
    dpram_monitor   mon;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      seqr = dpram_sequencer::type_id::create("seqr", this);
      drv  = dpram_driver::type_id::create("drv", this);
      mon  = dpram_monitor::type_id::create("mon", this);
    endfunction
    function void connect_phase(uvm_phase phase);
      drv.seq_item_port.connect(seqr.seq_item_export);
    endfunction
  endclass

  `uvm_analysis_imp_decl(_a)
  `uvm_analysis_imp_decl(_b)

  // Checks each read against a model of the memory. Accesses are handled a
  // clock edge at a time, in the RAM's order: every read of the edge sees
  // the memory before the edge's writes; then port A's writes, then B's.
  class dpram_scoreboard extends uvm_scoreboard;
    `uvm_component_utils(dpram_scoreboard)
    uvm_analysis_imp_a #(dpram_item, dpram_scoreboard) a_imp;
    uvm_analysis_imp_b #(dpram_item, dpram_scoreboard) b_imp;
    bit [31:0]   mem[int];
    dpram_item   edge_items[$];
    time         edge_stamp;
    int unsigned n_writes, n_reads, n_mismatches;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      a_imp = new("a_imp", this);
      b_imp = new("b_imp", this);
    endfunction
    function void write_a(dpram_item it); take(it); endfunction
    function void write_b(dpram_item it); take(it); endfunction
    function void take(dpram_item it);
      if (edge_items.size() != 0 && it.stamp != edge_stamp)
        flush();
      edge_stamp = it.stamp;
      edge_items.push_back(it);
    endfunction
    function bit [31:0] word(bit [9:0] addr);
      return mem.exists(addr[9:2]) ? mem[addr[9:2]] : 0;
    endfunction
    function void flush();
      foreach (edge_items[i]) begin
        dpram_item it = edge_items[i];
        if (it.we) continue;
        n_reads++;
        if (it.rdata != word(it.addr)) begin
          n_mismatches++;
          `uvm_error("SB_MISMATCH", $sformatf("%s: expected 'h%08h",
                     it.convert2string(), word(it.addr)))
        end
      end
      foreach (edge_items[i]) if (edge_items[i].we && edge_items[i].port == "a") write_word(edge_items[i]);
      foreach (edge_items[i]) if (edge_items[i].we && edge_items[i].port == "b") write_word(edge_items[i]);
      edge_items.delete();
    endfunction
    function void write_word(dpram_item it);
      bit [31:0] w = word(it.addr);
      for (int i = 0; i < 4; i++)
        if (it.be[i]) w[8*i +: 8] = it.data[8*i +: 8];
      mem[it.addr[9:2]] = w;
      n_writes++;
    endfunction
    function void check_phase(uvm_phase phase);
      if (edge_items.size() != 0) flush();
    endfunction
    function void report_phase(uvm_phase phase);
      `uvm_info("SB_REPORT", $sformatf("%0d writes, %0d reads checked, %0d mismatches",
                n_writes, n_reads, n_mismatches), UVM_NONE)
    endfunction
  endclass

  // Leaf: one write.
  class write_seq extends uvm_sequence #(dpram_item);
    rand bit [9:0]  waddr;
    rand bit [31:0] wdata;
    rand bit [3:0]  wbe;
    `uvm_object_utils(write_seq)
    constraint c_waddr { waddr[1:0] == 0; }
    constraint c_wbe   { wbe != 0; }
    function new(string name = "write_seq"); super.new(name); endfunction
    virtual task body();
      `uvm_do_with(req, { we == 1; addr == waddr; data == wdata; be == wbe; })
    endtask
  endclass

  // Leaf: one read.
  class read_seq extends uvm_sequence #(dpram_item);
    rand bit [9:0] raddr;
    `uvm_object_utils(read_seq)
    constraint c_raddr { raddr[1:0] == 0; }
    function new(string name = "read_seq"); super.new(name); endfunction
    virtual task body();
      `uvm_do_with(req, { we == 0; addr == raddr; })
    endtask
  endclass

  // Leaf: len full-word writes to consecutive words from base.
  class burst_write_seq extends uvm_sequence #(dpram_item);
    rand bit [9:0]    base;
    rand int unsigned len;
    rand bit [31:0]   bdata[8];
    `uvm_object_utils(burst_write_seq)
    constraint c_len  { len inside {[1:8]}; }
    constraint c_base { base[1:0] == 0; base <= 1024 - 4 * len; }
    constraint c_data { foreach (bdata[i]) bdata[i] != 0; }
    function new(string name = "burst_write_seq"); super.new(name); endfunction
    virtual task body();
      // data is set after randomize: Verilator's solver fails on an
      // inline constraint that indexes an array by the loop variable.
      for (int i = 0; i < len; i++) begin
        `uvm_create(req)
        start_item(req);
        if (!req.randomize() with { we == 1; addr == base + 4 * i; be == 4'hf; })
          `uvm_error("RND", "randomize failed")
        req.data = bdata[i];
        finish_item(req);
      end
    endtask
  endclass

  // Leaf: mostly writes, to the low quarter of the RAM.
  class rand_rw_seq extends uvm_sequence #(dpram_item);
    rand bit        is_write;
    rand bit [9:0]  rw_addr;
    rand bit [31:0] rw_data;
    `uvm_object_utils(rand_rw_seq)
    constraint c_addr  { rw_addr inside {[0:255]}; rw_addr[1:0] == 0; }
    constraint c_write { is_write dist {1 := 3, 0 := 1}; }
    function new(string name = "rand_rw_seq"); super.new(name); endfunction
    virtual task body();
      `uvm_do_with(req, { we == is_write; addr == rw_addr; data == rw_data; be == 4'hf; })
    endtask
  endclass

  // Virtual sequencer: one handle per port's sequencer.
  class dpram_vseqr extends uvm_sequencer;
    `uvm_component_utils(dpram_vseqr)
    dpram_sequencer seqr_a;
    dpram_sequencer seqr_b;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass

  // Writes four consecutive words on port A, then reads them back on port B.
  class vseq_fill_check extends uvm_sequence;
    rand bit [9:0] base;
    `uvm_object_utils(vseq_fill_check)
    `uvm_declare_p_sequencer(dpram_vseqr)
    constraint c_base { base[1:0] == 0; base <= 1024 - 16; }
    function new(string name = "vseq_fill_check"); super.new(name); endfunction
    virtual task body();
      write_seq ws;
      read_seq  rs;
      for (int i = 0; i < 4; i++)
        `uvm_do(ws, p_sequencer.seqr_a, -1, { waddr == base + 4 * i; })
      for (int i = 0; i < 4; i++)
        `uvm_do(rs, p_sequencer.seqr_b, -1, { raddr == base + 4 * i; })
    endtask
  endclass

  // Both ports busy at once, n times; each round ends with a burst on one
  // port or a read on the other.
  class vseq_port_mix extends uvm_sequence;
    rand int unsigned n;
    `uvm_object_utils(vseq_port_mix)
    `uvm_declare_p_sequencer(dpram_vseqr)
    constraint c_n { n inside {[1:4]}; }
    function new(string name = "vseq_port_mix"); super.new(name); endfunction
    virtual task body();
      rand_rw_seq     rw_a, rw_b;
      burst_write_seq bw;
      read_seq        rs;
      repeat (n) begin
        fork
          `uvm_do(rw_a, p_sequencer.seqr_a)
          `uvm_do(rw_b, p_sequencer.seqr_b)
        join
        randcase
          1: `uvm_do(bw, p_sequencer.seqr_a)
          1: `uvm_do(rs, p_sequencer.seqr_b)
        endcase
      end
    endtask
  endclass

  class dpram_env extends uvm_env;
    `uvm_component_utils(dpram_env)
    dpram_agent      port_a;
    dpram_agent      port_b;
    dpram_vseqr      vseqr;
    dpram_scoreboard sb;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      port_a = dpram_agent::type_id::create("port_a", this);
      port_b = dpram_agent::type_id::create("port_b", this);
      vseqr  = dpram_vseqr::type_id::create("vseqr", this);
      sb     = dpram_scoreboard::type_id::create("sb", this);
    endfunction
    function void connect_phase(uvm_phase phase);
      port_a.mon.port = "a";
      port_b.mon.port = "b";
      port_a.mon.ap.connect(sb.a_imp);
      port_b.mon.ap.connect(sb.b_imp);
      vseqr.seqr_a = port_a.seqr;
      vseqr.seqr_b = port_b.seqr;
    endfunction
    bit drained;
    // Keeps the run phase open two clocks after the last item, so the
    // monitors publish it.
    function void phase_ready_to_end(uvm_phase phase);
      if (phase.get_name() != "run" || drained) return;
      drained = 1;
      phase.raise_objection(this);
      fork begin #20; phase.drop_objection(this); end join_none
    endfunction
  endclass

  // The base every test extends, and the lifted test too (psslift uvm
  // --test-base): builds the env.
  class dpram_base_test extends uvm_test;
    `uvm_component_utils(dpram_base_test)
    dpram_env env;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      env = dpram_env::type_id::create("env", this);
    endfunction
  endclass

  // A write then a read of the same word, on each port.
  class dpram_smoke_test extends dpram_base_test;
    `uvm_component_utils(dpram_smoke_test)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    task run_phase(uvm_phase phase);
      write_seq ws = write_seq::type_id::create("ws");
      read_seq  rs = read_seq::type_id::create("rs");
      phase.raise_objection(this);
      repeat (4) begin
        if (!ws.randomize()) `uvm_error("RND", "randomize failed")
        ws.start(env.port_a.seqr);
        if (!rs.randomize() with { raddr == ws.waddr; }) `uvm_error("RND", "randomize failed")
        rs.start(env.port_b.seqr);
      end
      phase.drop_objection(this);
    endtask
  endclass

  // Runs one virtual sequence, named by +dpram.vseq= (default
  // vseq_fill_check), +dpram.count= times.
  class dpram_vseq_test extends dpram_base_test;
    `uvm_component_utils(dpram_vseq_test)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    task run_phase(uvm_phase phase);
      string name = "vseq_fill_check";
      int unsigned n = 1;
      void'($value$plusargs("dpram.vseq=%s", name));
      void'($value$plusargs("dpram.count=%d", n));
      phase.raise_objection(this);
      repeat (n) begin
        // Typed handles: randomize() through a base handle is not virtual
        // under Verilator.
        if (name == "vseq_fill_check") begin
          vseq_fill_check s = vseq_fill_check::type_id::create("vs");
          if (!s.randomize()) `uvm_error("RND", "randomize failed")
          s.start(env.vseqr);
        end else if (name == "vseq_port_mix") begin
          vseq_port_mix s = vseq_port_mix::type_id::create("vs");
          if (!s.randomize()) `uvm_error("RND", "randomize failed")
          s.start(env.vseqr);
        end else
          `uvm_fatal("NOVSEQ", {"no virtual sequence ", name})
      end
      phase.drop_objection(this);
    endtask
  endclass
endpackage
