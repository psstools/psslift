// The top: a clock, one interface per port, the RAM, and each port's
// interface handed to its agent through config_db.
module dpram_tb_top;
  import uvm_pkg::*;

  logic clk = 0;
  always #5 clk = ~clk;

  dpram_if port_a (clk);
  dpram_if port_b (clk);

  dpram u_dut (
    .clk     (clk),
    .a_en    (port_a.en),  .a_we    (port_a.we),    .a_be (port_a.be),
    .a_addr  (port_a.addr), .a_wdata (port_a.wdata), .a_rdata (port_a.rdata),
    .b_en    (port_b.en),  .b_we    (port_b.we),    .b_be (port_b.be),
    .b_addr  (port_b.addr), .b_wdata (port_b.wdata), .b_rdata (port_b.rdata)
  );

  initial begin
    uvm_config_db #(virtual dpram_if)::set(null, "uvm_test_top.env.port_a*", "vif", port_a);
    uvm_config_db #(virtual dpram_if)::set(null, "uvm_test_top.env.port_b*", "vif", port_b);
    run_test();
  end
endmodule
