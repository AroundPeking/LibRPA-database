#include <chrono>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

#ifdef BENCH_HIP
#include <hip/hip_runtime_api.h>
#include <hipblas/hipblas.h>
#else
#include <cblas.h>
#endif

namespace {
constexpr int devices_per_run = 1;
constexpr int threads_per_run = 1;
constexpr int repeats = 5;

void require(bool condition, const char* description) {
    if (!condition) {
        std::cerr << description << '\n';
        std::exit(2);
    }
}

double first_value(int row, int column) { return (row + 2 * column) % 17 - 8; }
double second_value(int row, int column) { return (3 * row + column) % 19 - 9; }

void initialize(std::vector<double>& first, std::vector<double>& second, int n) {
    for (int column = 0; column < n; ++column) {
        for (int row = 0; row < n; ++row) {
            const auto index = static_cast<size_t>(column) * n + row;
            first[index] = first_value(row, column);
            second[index] = second_value(row, column);
        }
    }
}

template <typename ReadElement>
void verify_result(int n, ReadElement read) {
    for (int row : {0, n / 2, n - 1}) {
        for (int column : {0, n / 2, n - 1}) {
            double expected = 0;
            for (int k = 0; k < n; ++k) expected += first_value(row, k) * second_value(k, column);
            require(read(static_cast<size_t>(column) * n + row) == expected, "DGEMM result mismatch");
        }
    }
}

void record_sample(std::ofstream& output, int n, int trial, double seconds) {
    require(std::isfinite(seconds) && seconds > 0, "Invalid DGEMM time");
    output << n << ',' << trial << ',' << seconds << '\n';
}

#ifdef BENCH_HIP
#define CHECK(call) require(static_cast<int>(call) == 0, #call)

void run(std::ofstream& output, int local_rank, int rank) {
    int devices = 0;
    CHECK(hipGetDeviceCount(&devices));
    require(devices == devices_per_run, "Expected one assigned and visible DCU");
    CHECK(hipSetDevice(local_rank));
    hipDeviceProp_t props{};
    CHECK(hipGetDeviceProperties(&props, local_rank));
    require(std::string(props.gcnArchName).find("gfx906") == 0, "Expected a gfx906 DCU");
    require(props.multiProcessorCount == 64 && props.clockRate == 1700000, "DCU differs from the 64-CU 1.70-GHz reference");
    char pci[32] = {};
    CHECK(hipDeviceGetPCIBusId(pci, sizeof(pci), local_rank));
    std::ofstream identity("raw/dcu-" + std::to_string(rank) + ".device");
    identity << props.name << '\n' << props.gcnArchName << '\n' << props.multiProcessorCount
             << '\n' << props.clockRate << '\n' << pci << '\n';

    hipStream_t stream;
    hipblasHandle_t handle;
    hipEvent_t start, stop;
    CHECK(hipStreamCreate(&stream));
    CHECK(hipblasCreate(&handle));
    CHECK(hipblasSetStream(handle, stream));
    CHECK(hipEventCreate(&start));
    CHECK(hipEventCreate(&stop));

    for (int n : {2048, 4096, 6144, 8192, 12288}) {
        const auto count = static_cast<size_t>(n) * n;
        const auto bytes = count * sizeof(double);
        double *a = nullptr, *b = nullptr, *c = nullptr;
        CHECK(hipMalloc(reinterpret_cast<void**>(&a), bytes));
        CHECK(hipMalloc(reinterpret_cast<void**>(&b), bytes));
        CHECK(hipMalloc(reinterpret_cast<void**>(&c), bytes));
        {
            std::vector<double> first(count), second(count);
            initialize(first, second, n);
            CHECK(hipMemcpy(a, first.data(), bytes, hipMemcpyHostToDevice));
            CHECK(hipMemcpy(b, second.data(), bytes, hipMemcpyHostToDevice));
            CHECK(hipMemset(c, 0, bytes));
        }
        const double alpha = 1.0, beta = 0.0;
        auto call = [&] {
            CHECK(hipblasDgemm(handle, HIPBLAS_OP_N, HIPBLAS_OP_N, n, n, n,
                              &alpha, a, n, b, n, &beta, c, n));
        };
        call();
        call();
        CHECK(hipStreamSynchronize(stream));
        verify_result(n, [c](size_t index) {
            double value;
            CHECK(hipMemcpy(&value, c + index, sizeof(value), hipMemcpyDeviceToHost));
            return value;
        });
        for (int trial = 0; trial < repeats; ++trial) {
            CHECK(hipEventRecord(start, stream));
            call();
            CHECK(hipEventRecord(stop, stream));
            CHECK(hipEventSynchronize(stop));
            float milliseconds = 0;
            CHECK(hipEventElapsedTime(&milliseconds, start, stop));
            record_sample(output, n, trial, milliseconds / 1000.0);
        }
        CHECK(hipFree(a));
        CHECK(hipFree(b));
        CHECK(hipFree(c));
    }
    CHECK(hipEventDestroy(start));
    CHECK(hipEventDestroy(stop));
    CHECK(hipblasDestroy(handle));
    CHECK(hipStreamDestroy(stream));
}
#else
void run(std::ofstream& output, int, int rank) {
    require(openblas_get_num_threads() == threads_per_run, "OpenBLAS thread count differs from production");
    require(openblas_get_parallel() == 2, "OpenBLAS must use the OpenMP runtime");
    std::ofstream identity("raw/cpu-" + std::to_string(rank) + ".library");
    identity << openblas_get_config() << '\n' << openblas_get_corename() << '\n';
    for (int n : {512, 1024, 1536, 2048, 3072}) {
        const auto count = static_cast<size_t>(n) * n;
        std::vector<double> a(count), b(count), c(count);
        initialize(a, b, n);
        auto call = [&] {
            cblas_dgemm(CblasColMajor, CblasNoTrans, CblasNoTrans, n, n, n,
                        1.0, a.data(), n, b.data(), n, 0.0, c.data(), n);
        };
        call();
        call();
        verify_result(n, [&c](size_t index) { return c[index]; });
        for (int trial = 0; trial < repeats; ++trial) {
            const auto start = std::chrono::steady_clock::now();
            call();
            const auto elapsed = std::chrono::steady_clock::now() - start;
            record_sample(output, n, trial, std::chrono::duration<double>(elapsed).count());
        }
    }
}
#endif
}

int main() {
#ifdef BENCH_HIP
    const char* prefix = "dcu";
#else
    const char* prefix = "cpu";
#endif
    std::ofstream output("raw/" + std::string(prefix) + "-0.csv");
    require(static_cast<bool>(output), "Could not create timing CSV");
    output << "n,trial,seconds\n" << std::setprecision(14);
    run(output, 0, 0);
    output.flush();
    require(static_cast<bool>(output), "Could not finish timing CSV");
}
