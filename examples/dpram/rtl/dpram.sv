// A 1 KiB dual-port RAM: 256 words of 32 bits, two identical ports on one
// clock, byte enables on writes, one cycle of read latency.
//
// Rules a bench must model:
// - read-first: a read returns the word as it was before this cycle's
//   writes, from either port;
// - both ports writing one word in the same cycle: port A's enabled bytes
//   are written, then port B's, so B wins where their byte enables overlap.
module dpram (
  input  logic        clk,
  input  logic        a_en,
  input  logic        a_we,
  input  logic [3:0]  a_be,
  input  logic [7:0]  a_addr,
  input  logic [31:0] a_wdata,
  output logic [31:0] a_rdata,
  input  logic        b_en,
  input  logic        b_we,
  input  logic [3:0]  b_be,
  input  logic [7:0]  b_addr,
  input  logic [31:0] b_wdata,
  output logic [31:0] b_rdata
);
  logic [31:0] mem [256];

  initial for (int i = 0; i < 256; i++) mem[i] = '0;

  always_ff @(posedge clk) begin
    if (a_en && !a_we) a_rdata <= mem[a_addr];
    if (b_en && !b_we) b_rdata <= mem[b_addr];
    for (int i = 0; i < 4; i++) begin
      if (a_en && a_we && a_be[i]) mem[a_addr][8*i +: 8] <= a_wdata[8*i +: 8];
    end
    for (int i = 0; i < 4; i++) begin
      if (b_en && b_we && b_be[i]) mem[b_addr][8*i +: 8] <= b_wdata[8*i +: 8];
    end
  end
endmodule
