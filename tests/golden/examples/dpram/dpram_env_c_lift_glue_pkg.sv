// Golden for tests/unit/test_dpram_golden.py
package dpram_env_c_lift_glue_pkg;
  import uvm_pkg::*;
  `include "uvm_macros.svh"
  import pssc_reg_pkg::*;
  import pssvm_pkg::*;
  import pssvm_uvm_pkg::*;
  import psslift_pkg::*;
  import dpram_env_c_rt_pkg::*;

  class dpram_env_c_lift_imp extends dpram_env_c_imp_base #(uvm_object);
    function new(string name = "");
      super.new(name);
    endfunction

    virtual task psslift_burst_write_seq(input string inst, input bit [9:0] base, input bit [31:0] len, input bit [31:0] bdata_0, input bit [31:0] bdata_1, input bit [31:0] bdata_2, input bit [31:0] bdata_3, input bit [31:0] bdata_4, input bit [31:0] bdata_5, input bit [31:0] bdata_6, input bit [31:0] bdata_7);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::burst_write_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = psslift_find #(uvm_pkg::uvm_sequencer_base)::at(psslift_root::map({inst, ".seqr"}, "uvm_test_top.env"));
      seq = dpram_tb_pkg::burst_write_seq::type_id::create({"psslift_", inst, "_burst_write_seq"});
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
          })
        `uvm_error("PSSLIFT", $sformatf("a constraint of burst_write_seq refused the PSS values (base=%0d len='h%0h bdata_0='h%0h bdata_1='h%0h bdata_2='h%0h bdata_3='h%0h bdata_4='h%0h bdata_5='h%0h bdata_6='h%0h bdata_7='h%0h); see lift-report.md", base, len, bdata_0, bdata_1, bdata_2, bdata_3, bdata_4, bdata_5, bdata_6, bdata_7))
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_rand_rw_seq(input string inst, input bit is_write, input bit [9:0] rw_addr, input bit [31:0] rw_data);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::rand_rw_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = psslift_find #(uvm_pkg::uvm_sequencer_base)::at(psslift_root::map({inst, ".seqr"}, "uvm_test_top.env"));
      seq = dpram_tb_pkg::rand_rw_seq::type_id::create({"psslift_", inst, "_rand_rw_seq"});
      if (!seq.randomize() with {
            is_write == local::is_write;
            rw_addr == local::rw_addr;
            rw_data == local::rw_data;
          })
        `uvm_error("PSSLIFT", $sformatf("a constraint of rand_rw_seq refused the PSS values (is_write=%0d rw_addr=%0d rw_data='h%0h); see lift-report.md", is_write, rw_addr, rw_data))
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_read_seq(input string inst, input bit [9:0] raddr);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::read_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = psslift_find #(uvm_pkg::uvm_sequencer_base)::at(psslift_root::map({inst, ".seqr"}, "uvm_test_top.env"));
      seq = dpram_tb_pkg::read_seq::type_id::create({"psslift_", inst, "_read_seq"});
      if (!seq.randomize() with {
            raddr == local::raddr;
          })
        `uvm_error("PSSLIFT", $sformatf("a constraint of read_seq refused the PSS values (raddr=%0d); see lift-report.md", raddr))
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task psslift_write_seq(input string inst, input bit [9:0] waddr, input bit [31:0] wdata, input bit [3:0] wbe);
      uvm_pkg::uvm_sequencer_base seqr;
      dpram_tb_pkg::write_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = psslift_find #(uvm_pkg::uvm_sequencer_base)::at(psslift_root::map({inst, ".seqr"}, "uvm_test_top.env"));
      seq = dpram_tb_pkg::write_seq::type_id::create({"psslift_", inst, "_write_seq"});
      if (!seq.randomize() with {
            waddr == local::waddr;
            wdata == local::wdata;
            wbe == local::wbe;
          })
        `uvm_error("PSSLIFT", $sformatf("a constraint of write_seq refused the PSS values (waddr=%0d wdata='h%0h wbe=%0d); see lift-report.md", waddr, wdata, wbe))
      seq_base = seq;
      seq_base.start(seqr);
    endtask

    virtual task read8(addr_handle_t addr, output bit [7:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("read8 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask

    virtual task read16(addr_handle_t addr, output bit [15:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("read16 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask

    virtual task read32(addr_handle_t addr, output bit [31:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("read32 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask

    virtual task read64(addr_handle_t addr, output bit [63:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("read64 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask

    virtual task write8(addr_handle_t addr, bit [7:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("write8 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask

    virtual task write16(addr_handle_t addr, bit [15:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("write16 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask

    virtual task write32(addr_handle_t addr, bit [31:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("write32 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask

    virtual task write64(addr_handle_t addr, bit [63:0] data);
      `uvm_fatal("PSSLIFT", $sformatf("write64 of 'h%0h: the lifted model has no memory accesses yet (psslift design 7.1.1)", addr))
    endtask
  endclass

  // Runs one export of the lifted model (+psslift.export=<action>) on
  // the image +pssvm.img=<image.zbc>, count times (+psslift.count=,
  // default 1); start it with a null sequencer.
  class dpram_env_c_lift_host_seq extends uvm_sequence #(uvm_sequence_item);
    `uvm_object_utils(dpram_env_c_lift_host_seq)
    string export_name;  // set, or taken from +psslift.export=
    int unsigned count;  // set, or taken from +psslift.count= (default 1)
    bit    ok;           // the VM's status after the last run

    function new(string name = "dpram_env_c_lift_host_seq");
      super.new(name);
    endfunction

    // The import object; override to add to it.
    virtual function dpram_env_c_lift_imp new_imp();
      dpram_env_c_lift_imp imp = new("psslift_imp");
      return imp;
    endfunction

    task body();
      pssvm_if vm;
      dpram_env_c_exp_if root;
      if (export_name == "")
        void'($value$plusargs("psslift.export=%s", export_name));
      if (export_name == "")
        `uvm_fatal("PSSLIFT", "no export to run: +psslift.export=<action> (an action of the lifted model)")
      if (count == 0 && !$value$plusargs("psslift.count=%d", count))
        count = 1;
      vm = pssvm::load();
      if (vm == null)
        `uvm_fatal("PSSLIFT", "cannot load the PSS image: +pssvm.img=<image.zbc> (see the PSSVM-ERROR above)")
      // A failed call is a uvm_error (a fatal a uvm_fatal), id PSSVM.
      vm.add_listener(pssvm_uvm_listener::get());
      root = dpram_env_c_rt::create(vm, new_imp());
      if (root == null)
        `uvm_fatal("PSSLIFT", {"dpram_env_c_rt::create: ", vm.error()})
      if (vm.find_action(export_name) == null)
        `uvm_fatal("PSSLIFT", {"+psslift.export=", export_name, ": ", vm.error()})
      repeat (count) begin
        vm.traverse(export_name);
        ok = vm.status() != 0;
        if (!ok) break;
      end
    endtask
  endclass
endpackage
