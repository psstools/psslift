// Golden for tests/unit/test_dpram_golden.py
class dpram_env_c_lift_test extends dpram_tb_pkg::dpram_base_test;
  `uvm_component_utils(dpram_env_c_lift_test)

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  task run_phase(uvm_phase phase);
    dpram_env_c_lift_host_seq seq;
    phase.raise_objection(this);
    seq = dpram_env_c_lift_host_seq::type_id::create("psslift_host_seq");
    seq.start(null);
    if (!seq.passed())
      `uvm_error("PSSLIFT", {seq.action, " failed; the PSSVM errors above say where"})
    phase.drop_objection(this);
  endtask
endclass
