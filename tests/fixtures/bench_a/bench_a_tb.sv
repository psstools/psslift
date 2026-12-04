// Bench A's testbench (plan P1d): a TLM-only env with two bus agents whose
// drivers record every item it is given, a base test that builds the env,
// and the top module. Compile after bench_a.sv.
`include "uvm_macros.svh"
package bench_a_tb;
  import uvm_pkg::*;
  import bench_a::*;

  // Completes each item at once and prints it, so a run's log shows what
  // the sequences sent; checks it against the constraints of the sequence
  // that sent it (a violation is a uvm_error, id BUS_CHECK).
  class bus_driver extends uvm_driver #(bus_item);
    `uvm_component_utils(bus_driver)
    int unsigned n_items;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void check_item(bus_item it);
      write_seq ws;
      read_seq  rs;
      string    bad;
      if ($cast(ws, it.get_parent_sequence())) begin
        if (it.op != WRITE)            bad = "op != WRITE";
        else if (it.addr != ws.base_addr) bad = "addr != base_addr";
        else if (it.data != ws.wdata)  bad = "data != wdata";
        else if (!(ws.count inside {[1:8]})) bad = $sformatf("count %0d not in [1:8]", ws.count);
      end else if ($cast(rs, it.get_parent_sequence())) begin
        if (it.op != READ)             bad = "op != READ";
        else if (it.addr != rs.addr)   bad = "addr != read_seq.addr";
      end else
        bad = "item from no known sequence";
      if (bad != "")
        `uvm_error("BUS_CHECK", bad)
    endfunction
    // The sending sequence's fields the item does not show.
    function string seq_fields(bus_item it);
      write_seq ws;
      if ($cast(ws, it.get_parent_sequence()))
        return $sformatf(" count=%0d", ws.count);
      return "";
    endfunction
    task run_phase(uvm_phase phase);
      forever begin
        seq_item_port.get_next_item(req);
        n_items++;
        check_item(req);
        if (req.op == READ)
          req.rdata = ~req.addr;
        `uvm_info("BUS_ITEM", $sformatf("%s op=%s addr='h%0h data='h%0h%s",
                  get_full_name(), req.op.name(), req.addr, req.data,
                  seq_fields(req)), UVM_LOW)
        seq_item_port.item_done();
      end
    endtask
  endclass

  class bus_agent extends uvm_agent;
    `uvm_component_utils(bus_agent)
    bus_sequencer seqr;
    bus_driver    drv;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      seqr = bus_sequencer::type_id::create("seqr", this);
      drv = bus_driver::type_id::create("drv", this);
    endfunction
    function void connect_phase(uvm_phase phase);
      drv.seq_item_port.connect(seqr.seq_item_export);
    endfunction
  endclass

  // Virtual sequencer: no items, one handle per agent's sequencer (P3a).
  class bench_a_vseqr extends uvm_sequencer;
    `uvm_component_utils(bench_a_vseqr)
    bus_sequencer seqr1;
    bus_sequencer seqr2;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass

  // Compositional: every statement is a sub-sequence start or control the
  // activity table covers (fork/join, repeat, if, randcase) (P3a).
  class vseq_mix extends uvm_sequence;
    rand int unsigned n;
    rand bit both;
    `uvm_object_utils(vseq_mix)
    `uvm_declare_p_sequencer(bench_a_vseqr)
    constraint c_n { n inside {[1:3]}; }
    function new(string name = "vseq_mix"); super.new(name); endfunction
    virtual task body();
      write_seq ws;
      read_seq  rs;
      repeat (n) begin
        fork
          `uvm_do(ws, p_sequencer.seqr1, -1, { count == 1; })
          `uvm_do(rs, p_sequencer.seqr2)
        join
      end
      if (both)
        `uvm_do(ws, p_sequencer.seqr2)
      randcase
        3: `uvm_do(ws, p_sequencer.seqr1)
        1: `uvm_do(rs, p_sequencer.seqr1)
      endcase
    endtask
  endclass

  // Mixed: a delay between starts is outside the activity table, so the
  // whole body falls back to a leaf (P3a).
  class vseq_fallback extends uvm_sequence;
    `uvm_object_utils(vseq_fallback)
    `uvm_declare_p_sequencer(bench_a_vseqr)
    function new(string name = "vseq_fallback"); super.new(name); endfunction
    virtual task body();
      write_seq ws;
      `uvm_do(ws, p_sequencer.seqr1)
      #10;
      `uvm_do(ws, p_sequencer.seqr2)
    endtask
  endclass

  class bench_a_env extends uvm_env;
    `uvm_component_utils(bench_a_env)
    bus_agent agent;
    bus_agent agent2;  // a second instance, to steer actions to (P2.6)
    bench_a_vseqr vseqr;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      agent = bus_agent::type_id::create("agent", this);
      agent2 = bus_agent::type_id::create("agent2", this);
      vseqr = bench_a_vseqr::type_id::create("vseqr", this);
    endfunction
    function void connect_phase(uvm_phase phase);
      vseqr.seqr1 = agent.seqr;
      vseqr.seqr2 = agent2.seqr;
    endfunction
  endclass

  // The base the lifted test extends (psslift uvm --test-base).
  class bench_a_base_test extends uvm_test;
    `uvm_component_utils(bench_a_base_test)
    bench_a_env env;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      env = bench_a_env::type_id::create("env", this);
    endfunction
    function void report_phase(uvm_phase phase);
      `uvm_info("BUS_ITEMS", $sformatf("%0d items driven",
                env.agent.drv.n_items + env.agent2.drv.n_items), UVM_NONE)
    endfunction
  endclass

  // Starts the bench sequence the lifted export stands for (write_seq, or
  // read_seq if +psslift.export= names read_seq) natively, +psslift.count=
  // times, so its value spread can be set beside the lifted runs' (P1d.3).
  class native_test extends bench_a_base_test;
    `uvm_component_utils(native_test)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    task run_phase(uvm_phase phase);
      string export_name;
      int unsigned n = 1;
      bit read = 0;
      void'($value$plusargs("psslift.export=%s", export_name));
      void'($value$plusargs("psslift.count=%d", n));
      for (int i = 0; i + 8 <= export_name.len(); i++)
        if (export_name.substr(i, i + 7) == "read_seq") read = 1;
      phase.raise_objection(this);
      repeat (n) begin
        uvm_sequence_base s;
        if (read) s = read_seq::type_id::create("rs");
        else      s = write_seq::type_id::create("ws");
        if (!s.randomize())
          `uvm_error("NATIVE", "randomize failed")
        s.start(env.agent.seqr);
      end
      phase.drop_objection(this);
    endtask
  endclass

  // Starts vseq_mix natively on the virtual sequencer, +psslift.count=
  // times, for the lifted compound action to be set beside (P3a).
  class vseq_test extends bench_a_base_test;
    `uvm_component_utils(vseq_test)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    task run_phase(uvm_phase phase);
      int unsigned n = 1;
      void'($value$plusargs("psslift.count=%d", n));
      phase.raise_objection(this);
      repeat (n) begin
        vseq_mix s = vseq_mix::type_id::create("vs");
        if (!s.randomize())
          `uvm_error("NATIVE", "randomize failed")
        s.start(env.vseqr);
      end
      phase.drop_objection(this);
    endtask
  endclass
endpackage

module bench_a_top;
  import uvm_pkg::*;
  initial run_test();
endmodule
