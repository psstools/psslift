// One port of the dual-port RAM, as a driver and a monitor see it.
interface dpram_if (input logic clk);
  logic        en;
  logic        we;
  logic [3:0]  be;
  logic [7:0]  addr;   // word address
  logic [31:0] wdata;
  logic [31:0] rdata;  // valid the cycle after a read
endinterface
