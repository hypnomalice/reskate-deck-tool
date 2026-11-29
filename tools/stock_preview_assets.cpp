#include "modding/models/model_materials.h"
#include "modding/textures/dds_codec.h"
#include "sdk/assets/frostbite_asset_manager.h"
#include "sdk/resources/mesh_set.h"
#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string_view>

namespace fs = std::filesystem;
namespace sdk = reskate::sdk;
namespace models = reskate::modding::models;
namespace textures = reskate::modding::textures;

template<class Value>
void write_value(std::ofstream& stream, const Value& value) {
    stream.write(reinterpret_cast<const char*>(&value), sizeof(value));
}

int wmain(int argc, wchar_t* argv[]) try {
    if (argc != 3) throw std::runtime_error("Usage: stock-preview-assets <Skate folder> <new local cache>");
    const fs::path output(argv[2]);
    if (fs::exists(output)) throw std::runtime_error("The preview cache destination already exists.");
    const auto database = sdk::assets::FrostbiteAssetManager::load_sync(fs::path(argv[1]), nullptr, false);
    const auto* asset = database.find("characters/skateboard/static/static_skateboard_mesh",
        sdk::assets::AssetKind::resource);
    if (!asset) throw std::runtime_error("Stock skateboard mesh is unavailable in this installation.");
    const auto mesh = sdk::resources::load_mesh_set(database, *asset);
    const auto materials = models::load_model_materials(database, *asset, mesh);
    fs::create_directories(output);
    std::ofstream geometry(output / "stock-board.bin", std::ios::binary);
    geometry.exceptions(std::ios::badbit | std::ios::failbit);
    geometry.write("RSBOARD1", 8);
    constexpr std::string_view names[] = {"Wheel_mat", "Skateboard_base_mat", "mat_skateboard_top", "Truck_Mat"};
    for (auto name : names) {
        const auto section = std::ranges::find_if(mesh.sections, [name](const auto& s) { return s.name == name; });
        if (section == mesh.sections.end() || section->depth_only() || section->positions.empty() ||
            section->positions.size() != section->textureCoordinates.size() ||
            section->positions.size() != section->normals.size() || section->indices.empty() ||
            section->indices.size() % 3 != 0) {
            throw std::runtime_error("Missing or invalid stock board section: " + std::string(name));
        }
        write_value(geometry, static_cast<std::uint32_t>(section->positions.size()));
        write_value(geometry, static_cast<std::uint32_t>(section->indices.size()));
        for (std::size_t i = 0; i < section->positions.size(); ++i) {
            write_value(geometry, section->positions[i]);
            write_value(geometry, section->normals[i]);
            write_value(geometry, section->textureCoordinates[i]);
        }
        geometry.write(reinterpret_cast<const char*>(section->indices.data()),
            section->indices.size() * sizeof(std::uint32_t));
        const auto material = std::ranges::find_if(materials.materials, [name](const auto& m) { return m.section == name; });
        if (material == materials.materials.end() || !material->baseColor)
            throw std::runtime_error("Missing stock texture for " + std::string(name));
        const auto dds = textures::write_dds(*material->baseColor, true, material->baseColorSurface, false);
        std::ofstream image(output / (std::string(name) + ".dds"), std::ios::binary);
        image.exceptions(std::ios::badbit | std::ios::failbit);
        image.write(reinterpret_cast<const char*>(dds.data()), dds.size());
        std::cout << name << ": " << section->positions.size() << " vertices, "
                  << section->indices.size() / 3 << " triangles, colour texture exported\n";
    }
    return 0;
} catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
}
