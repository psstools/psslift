// Bench B's tests and top module. Compile after bench_b_ral.sv,
// bench_b_env.sv and bench_b_seq.sv.
`include "uvm_macros.svh"
package bench_b_tb;
  import uvm_pkg::*;
  import bench_b_env_pkg::*;
  import bench_b_seq_pkg::*;

  // The base the lifted test extends. Tests that run transfers start the
  // interrupt service themselves, and stop it at the end of run_phase.
  class bench_b_base_test extends uvm_test;
    `uvm_component_utils(bench_b_base_test)
    dma_env      env;
    dma_cfg      cfg;
    dma_isr_vseq m_isr;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      super.build_phase(phase);
      cfg = dma_cfg::type_id::create("cfg");
      uvm_config_db #(dma_cfg)::set(this, "env", "cfg", cfg);
      env = dma_env::type_id::create("env", this);
    endfunction
    task start_isr();
      m_isr = dma_isr_vseq::type_id::create("isr");
      m_isr.env = env;
      fork
        m_isr.start(null);
      join_none
    endtask
    task stop_isr();
      m_isr.request_stop();
      `uvm_info("ISR", $sformatf("%0d interrupts", m_isr.n_irq), UVM_LOW)
    endtask
  endclass

  // The interrupt service runs beside whatever a derived test does: a base for
  // a lifted test whose transfers end by interrupt.
  class bench_b_isr_test extends bench_b_base_test;
    `uvm_component_utils(bench_b_isr_test)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void start_of_simulation_phase(uvm_phase phase);
      super.start_of_simulation_phase(phase);
      fork
        start_isr();
      join_none
    endfunction
    function void report_phase(uvm_phase phase);
      super.report_phase(phase);
      `uvm_info("ISR", $sformatf("%0d interrupts", m_isr.n_irq), UVM_LOW)
    endfunction
  endclass

  // Runs every virtual sequence as the bench's authors would,
  // +bench_b.count= times each.
  class native_test extends bench_b_base_test;
    `uvm_component_utils(native_test)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    task run_phase(uvm_phase phase);
      int unsigned count = 1;
      void'($value$plusargs("bench_b.count=%d", count));
      phase.raise_objection(this);
      start_isr();
      repeat (count) begin
        dma_word_vseq w = dma_word_vseq::type_id::create("w");
        dma_par_vseq  p = dma_par_vseq::type_id::create("p");
        w.env = env;
        if (!w.randomize()) `uvm_error("NATIVE", "randomize failed")
        w.start(null);
        for (int hs = 0; hs < 2; hs++) begin
          dma_xfer_seq s = dma_xfer_seq::type_id::create("s");
          s.env = env;
          s.xfer = dma_xfer::type_id::create("x");
          s.xfer.num_ch = cfg.ch_count;
          s.xfer.hs = hs[0];
          s.xfer.not_ch = 4'b0001;
          if (!s.xfer.randomize()) `uvm_error("NATIVE", "randomize failed")
          s.start(null);
        end
        p.env = env;
        p.num_ch = cfg.ch_count;
        if (!p.randomize() with { n >= 2; }) `uvm_error("NATIVE", "randomize failed")
        p.start(null);
      end
      stop_isr();
      phase.drop_objection(this);
    endtask
  endclass
endpackage

module bench_b_top;
  import uvm_pkg::*;
  bit clk;
  always #5 clk = !clk;
  bench_b_clk_if ck(clk);
  initial begin
    uvm_config_db #(virtual bench_b_clk_if)::set(null, "uvm_test_top.*", "vif", ck);
    run_test();
  end
endmodule
