// Golden for tests/unit/test_dpram_golden.py
package dpram_env_c_lift_glue_pkg;
  import uvm_pkg::*;
  `include "uvm_macros.svh"
  import pssvm_pkg::*;
  import pss_uvm_pkg::*;
  import pss_uvm_pssvm_pkg::*;
  import dpram_env_c_rt_pkg::*;

  class dpram_env_c_lift_imp extends pss_uvm_imp #(dpram_env_c_imp_base #(uvm_object));
    function new(string name = "");
      super.new(name);
    endfunction

    virtual task psslift_burst_write_seq(input bit [63:0] component_h, input bit [9:0] base, input bit [31:0] len, input bit [31:0] bdata_0, input bit [31:0] bdata_1, input bit [31:0] bdata_2, input bit [31:0] bdata_3, input bit [31:0] bdata_4, input bit [31:0] bdata_5, input bit [31:0] bdata_6, input bit [31:0] bdata_7);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::burst_write_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = pss_uvm_handle #(uvm_pkg::uvm_sequencer_base)::get(psslift_seqr(component_h, "seqr", "burst_write_seq"));
      if (seqr == null) return;  // the fatal is out; $finish may return
      seq = dpram_tb_pkg::burst_write_seq::type_id::create({"psslift_", seqr.get_full_name(), "_burst_write_seq"});
      if (!seq.randomize() with {
            base == local::base;
            len == local::len;
            bdata[0] == local::bdata_0;
            bdata[1] == local::bdata_1;
            bdata[2] == local::bdata_2;
            bdata[3] == local::bdata_3;
            bdata[4] == local::bdata_4;
            bdata[5] == local::bdata_5;
            bdata[6] == local::bdata_6;
            bdata[7] == local::bdata_7;
          }) begin
        `uvm_error("PSSLIFT", $sformatf("a constraint of burst_write_seq refused the PSS values (base=%0d len='h%0h bdata_0='h%0h bdata_1='h%0h bdata_2='h%0h bdata_3='h%0h bdata_4='h%0h bdata_5='h%0h bdata_6='h%0h bdata_7='h%0h); see lift-report.md", base, len, bdata_0, bdata_1, bdata_2, bdata_3, bdata_4, bdata_5, bdata_6, bdata_7))
        return;  // not started: its values are not PSS's
      end
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_rand_rw_seq(input bit [63:0] component_h, input bit is_write, input bit [9:0] rw_addr, input bit [31:0] rw_data);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::rand_rw_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = pss_uvm_handle #(uvm_pkg::uvm_sequencer_base)::get(psslift_seqr(component_h, "seqr", "rand_rw_seq"));
      if (seqr == null) return;  // the fatal is out; $finish may return
      seq = dpram_tb_pkg::rand_rw_seq::type_id::create({"psslift_", seqr.get_full_name(), "_rand_rw_seq"});
      if (!seq.randomize() with {
            is_write == local::is_write;
            rw_addr == local::rw_addr;
            rw_data == local::rw_data;
          }) begin
        `uvm_error("PSSLIFT", $sformatf("a constraint of rand_rw_seq refused the PSS values (is_write=%0d rw_addr=%0d rw_data='h%0h); see lift-report.md", is_write, rw_addr, rw_data))
        return;  // not started: its values are not PSS's
      end
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_read_seq(input bit [63:0] component_h, input bit [9:0] raddr);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::read_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = pss_uvm_handle #(uvm_pkg::uvm_sequencer_base)::get(psslift_seqr(component_h, "seqr", "read_seq"));
      if (seqr == null) return;  // the fatal is out; $finish may return
      seq = dpram_tb_pkg::read_seq::type_id::create({"psslift_", seqr.get_full_name(), "_read_seq"});
      if (!seq.randomize() with {
            raddr == local::raddr;
          }) begin
        `uvm_error("PSSLIFT", $sformatf("a constraint of read_seq refused the PSS values (raddr=%0d); see lift-report.md", raddr))
        return;  // not started: its values are not PSS's
      end
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_vseq_fill_check(input bit [63:0] component_h, input bit [9:0] base);
      dpram_tb_pkg::dpram_vseqr seqr;
      dpram_tb_pkg::vseq_fill_check seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      if (component_h == 0)  // the root component is the env itself
        component_h = pss_uvm_handle_table::to_handle(get_root());
      seqr = pss_uvm_handle #(dpram_tb_pkg::dpram_vseqr)::get(psslift_seqr(component_h, "vseqr", "vseq_fill_check"));
      if (seqr == null) return;  // the fatal is out; $finish may return
      seq = dpram_tb_pkg::vseq_fill_check::type_id::create({"psslift_", seqr.get_full_name(), "_vseq_fill_check"});
      if (!seq.randomize() with {
            base == local::base;
          }) begin
        `uvm_error("PSSLIFT", $sformatf("a constraint of vseq_fill_check refused the PSS values (base=%0d); see lift-report.md", base))
        return;  // not started: its values are not PSS's
      end
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_vseq_port_mix(input bit [63:0] component_h, input bit [31:0] n);
      dpram_tb_pkg::dpram_vseqr seqr;
      dpram_tb_pkg::vseq_port_mix seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      if (component_h == 0)  // the root component is the env itself
        component_h = pss_uvm_handle_table::to_handle(get_root());
      seqr = pss_uvm_handle #(dpram_tb_pkg::dpram_vseqr)::get(psslift_seqr(component_h, "vseqr", "vseq_port_mix"));
      if (seqr == null) return;  // the fatal is out; $finish may return
      seq = dpram_tb_pkg::vseq_port_mix::type_id::create({"psslift_", seqr.get_full_name(), "_vseq_port_mix"});
      if (!seq.randomize() with {
            n == local::n;
          }) begin
        `uvm_error("PSSLIFT", $sformatf("a constraint of vseq_port_mix refused the PSS values (n='h%0h); see lift-report.md", n))
        return;  // not started: its values are not PSS's
      end
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_write_seq(input bit [63:0] component_h, input bit [9:0] waddr, input bit [31:0] wdata, input bit [3:0] wbe);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::write_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = pss_uvm_handle #(uvm_pkg::uvm_sequencer_base)::get(psslift_seqr(component_h, "seqr", "write_seq"));
      if (seqr == null) return;  // the fatal is out; $finish may return
      seq = dpram_tb_pkg::write_seq::type_id::create({"psslift_", seqr.get_full_name(), "_write_seq"});
      if (!seq.randomize() with {
            waddr == local::waddr;
            wdata == local::wdata;
            wbe == local::wbe;
          }) begin
        `uvm_error("PSSLIFT", $sformatf("a constraint of write_seq refused the PSS values (waddr=%0d wdata='h%0h wbe=%0d); see lift-report.md", waddr, wdata, wbe))
        return;  // not started: its values are not PSS's
      end
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    // The handle of the sequencer to run `seq` on: `name` below the component
    // with the handle given, or that component itself when `name` is "".
    protected function bit [63:0] psslift_seqr(bit [63:0] component_h, string name, string seq);
      uvm_component top = pss_uvm_handle #(uvm_component)::get(component_h);
      uvm_component c = top;
      if (top == null)
        `uvm_fatal("PSSLIFT", {seq, " has no UVM component to run in: its PSS ",
          "component has no `fullname`, or the bench did not create that component; ",
          "see lift-report.md"})
      else if (name != "") begin
        c = psslift_below(top, name);
        if (c == null)
          `uvm_fatal("PSSLIFT", {seq, " has no sequencer to run on: no '", name,
            "' in '", top.get_full_name(), "'"})
      end
      return pss_uvm_handle_table::to_handle(c);
    endfunction

    // The component at `path` below `top`, or null.
    protected function uvm_component psslift_below(uvm_component top, string path);
      string names[$];
      uvm_split_string(path, ".", names);
      foreach (names[i]) begin
        if (!top.has_child(names[i])) return null;
        top = top.get_child(names[i]);
      end
      return top;
    endfunction
  endclass

  // Runs one export of the lifted model (+psslift.export=<action>) on
  // the image +pssvm.img=<image.zbc>, count times (+psslift.count=,
  // default 1); start it with a null sequencer. passed() is the verdict.
  class dpram_env_c_lift_host_seq extends pss_uvm_host_seq #(dpram_env_c_exp_if);
    `uvm_object_utils(dpram_env_c_lift_host_seq)
    // `action`, the export to run: set, or taken from +psslift.export=
    int unsigned count;  // set, or taken from +psslift.count= (default 1)
    string root_inst;    // the env to run in: set, or taken from +psslift.root=

    function new(string name = "dpram_env_c_lift_host_seq");
      super.new(name);
    endfunction

    // The import object; override to add to it.
    virtual function dpram_env_c_lift_imp new_imp();
      dpram_env_c_lift_imp imp = new("psslift_imp");
      return imp;
    endfunction

    // Loads the image and creates the model; not called when `pss` is set.
    virtual function void new_model();
      dpram_env_c_lift_imp imp = new_imp();
      pssvm_if vm;
      uvm_component env;
      if (root_inst == "")
        void'($value$plusargs("psslift.root=%s", root_inst));
      if (root_inst == "")
        root_inst = "uvm_test_top.env";
      env = uvm_root::get().find(root_inst);
      if (env == null)
        `uvm_fatal("PSSLIFT", {"no component at '", root_inst, "', the env to run the lifted model in (+psslift.root=<path>)"})
      imp.set_root(env);
      vm = pss_uvm_load();  // +pssvm.img=
      if (vm == null) return;
      pss = dpram_env_c_rt::create(vm, imp);
      if (pss == null)
        `uvm_fatal("PSSLIFT", {"dpram_env_c_rt::create: ", vm.error()})
    endfunction

    virtual task body();
      if (action == "")
        void'($value$plusargs("psslift.export=%s", action));
      if (action == "")
        `uvm_fatal("PSSLIFT", "no export to run: +psslift.export=<action> (an action of the lifted model)")
      if (count == 0 && !$value$plusargs("psslift.count=%d", count))
        count = 1;
      if (pss == null)
        new_model();
      super.body();
    endtask

    virtual task run_actions();
      pssvm_if vm = get_vm();
      if (vm.find_action(action) == null)
        `uvm_fatal("PSSLIFT", {"+psslift.export=", action, ": ", vm.error()})
      repeat (count) begin
        super.run_actions();
        if (failures.size() != 0) break;
      end
    endtask
  endclass
endpackage
